import os, shutil, socket, sys, tempfile, time, unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from voxtop import queues as Q

NOW = time.mktime((2026, 3, 5, 12, 0, 0, 0, 0, -1))
names = lambda items: [i["name"] for i in items]


class Parsers(unittest.TestCase):
    def test_seconds(self):
        self.assertEqual([Q.seconds(t) for t in ("1-02:03:04", "26:03:04", "3:04", "0:00", "INVALID", "")],
                         [93784, 93784, 184, 0, None, None])

    def test_slurm(self):
        q = Q.parse_slurm("""\
1201|RUNNING|ann|1-02:03:04|2026-03-04T09:00:00|node07|train big | model
1202_3|COMPLETING|bob|5:00|2026-03-05T11:00:00|node08|sweep
1204_[4-10%2]|PENDING|bob|0:00|2026-03-05T11:00:00|(Priority)|sweep
1205|PENDING|cy|0:00|N/A|(ReqNodeNotAvail, UnavailableNodes:node[01-02])|x
1199|FAILED|cy|1:00|2026-03-05T11:00:00|(NonZeroExitCode)|old
""", NOW)
        self.assertEqual(q["source"], "Slurm")
        self.assertEqual(q["running"][0], dict(id="1201", name="train big | model", user="ann", age=93784, note="node07"))
        self.assertEqual(q["running"][1]["note"], "completing node08")
        self.assertEqual(q["waiting"][0], dict(id="1204_[4-10%2]", name="sweep", user="bob", age=3600, note="Priority"))
        self.assertIsNone(q["waiting"][1]["age"])
        self.assertEqual((len(q["running"]), len(q["waiting"]), q["done"], q["failed"]), (2, 2, None, None))
        self.assertEqual(Q.parse_slurm("")["running"], [])
        self.assertIsNone(Q.parse_slurm("slurm_load_jobs error: Unable to contact slurm controller"))

    PBS = """\
Job Id: 501.head.example.org
    Job_Name = md run
    Job_Owner = ann@login.example.org
    resources_used.walltime = 26:03:04
    job_state = R
    queue = batch
    Variable_List = PBS_O_HOME=/home/ann,PBS_O_LANG=C,
\tPBS_O_PATH=/usr/bin
    qtime = Wed Mar  4 09:00:00 2026

Job Id: 502[].head.example.org
    Job_Name = a_very_long_job_name_that_is_wrapped_by_the_program_because_it_
\tis_long
    Job_Owner = bob@login.example.org
    job_state = Q
    queue = batch
    comment = Not Running: Insufficient amount of resource: ncpus
    qtime = Thu Mar  5 11:00:00 2026

Job Id: 503.head.example.org
    Job_Name = later
    Job_Owner = bob@login.example.org
    job_state = H
    queue = batch

Job Id: 400.head.example.org
    Job_Name = finished
    job_state = C
"""

    def test_pbs(self):
        q = Q.parse_pbs(self.PBS, NOW)
        self.assertEqual(q["running"], [dict(id="501", name="md run", user="ann", age=93784, note="batch")])
        self.assertEqual([(w["id"], w["age"], w["note"]) for w in q["waiting"]],
                         [("502[]", 3600, "Not Running: Insufficient amount of resource: ncpus"), ("503", None, "held")])
        self.assertTrue(q["waiting"][0]["name"].endswith("because_it_is_long"))
        self.assertEqual(Q.parse_pbs("")["waiting"], [])
        self.assertIsNone(Q.parse_pbs("qstat: cannot connect to server"))

    SGE = """<?xml version='1.0'?>
<job_info  xmlns:xsd="http://www.w3.org/2001/XMLSchema">
  <queue_info>
    <job_list state="running">
      <JB_job_number>31</JB_job_number><JAT_prio>0.555</JAT_prio><JB_name>align &amp; sort</JB_name><JB_owner>ann</JB_owner>
      <state>r</state><JAT_start_time>2026-03-05T11:00:00</JAT_start_time>
      <queue_name>all.q@node1</queue_name><slots>4</slots><tasks>2</tasks>
    </job_list>
  </queue_info>
  <job_info>
    <job_list state="pending">
      <JB_job_number>32</JB_job_number><JB_name>next</JB_name><JB_owner>bob</JB_owner>
      <state>Eqw</state><JB_submission_time>2026-03-05T11:30:00.123</JB_submission_time>
      <queue_name></queue_name><slots>1</slots><tasks>1-9:1</tasks>
    </job_list>
  </job_info>
</job_info>"""

    def test_sge(self):
        q = Q.parse_sge(self.SGE, NOW)
        self.assertEqual(q["running"], [dict(id="31[2]", name="align & sort", user="ann", age=3600, note="all.q@node1")])
        self.assertEqual(q["waiting"], [dict(id="32[1-9:1]", name="next", user="bob", age=1800, note="error")])
        self.assertEqual(Q.parse_sge("<job_info><queue_info/><job_info/></job_info>")["running"], [])
        for other in ("", "qstat: invalid option -- 'm'", "<Data><Job/></Data>"):  # the last one is Torque's own XML
            self.assertIsNone(Q.parse_sge(other))

    def test_lsf(self):
        q = Q.parse_lsf("""\
701|0|RUN|ann|93 second(s)|Mar  5 11:00|normal|blast | all
702|5|PEND|bob|-|Mar  5 11:00|night|arr[5]
703|0|PSUSP|bob|-|Dec 31 12:00|night|old
704|0|SSUSP|bob|60 second(s)|Mar  5 11:00|night|paused
""", NOW)
        self.assertEqual(q["running"][0], dict(id="701", name="blast | all", user="ann", age=93, note="normal"))
        self.assertEqual(q["running"][1]["note"], "ssusp night")
        self.assertEqual(q["waiting"][0], dict(id="702[5]", name="arr[5]", user="bob", age=3600, note="night"))
        self.assertAlmostEqual(q["waiting"][1]["age"], 64 * 86400, delta=7200)  # last year
        self.assertEqual(Q.parse_lsf("No unfinished job found\n")["running"], [])
        self.assertIsNone(Q.parse_lsf("Failed in an LSF library call: LIM is down; try later. Command not executed."))

    def test_tsp(self):
        head = "ID   State      Output               E-Level  Times(r/u/s)   Command [run=1/1]\n"
        q = Q.parse_tsp(head + """\
3    running    /tmp/ts-out.a1B2c3                           python3 train.py --lr 0.1
4    queued     (file)                                       [eval]sh eval.sh
5    queued     (file)                                       [3]&& echo done
0    finished   /tmp/ts-out.d4E5f6   0        1.02/0.50/0.10 ls -l
1    finished   /tmp/ts-out.g7H8i9   127      0.00/0.00/0.00 nope
2    skipped    (no output)                                  [1]&& true
""", user="ann")
        self.assertEqual(q["running"], [dict(id="3", name="python3 train.py --lr 0.1", user="ann", age=None, note="")])
        self.assertEqual(names(q["waiting"]), ["eval", "[3]&& echo done"])
        self.assertEqual((q["done"], q["failed"]), (1, 1))
        self.assertEqual(Q.parse_tsp(head)["running"], [])
        self.assertIsNone(Q.parse_tsp("Mar 05 12:00:00 some line"))

    def test_command(self):
        q = Q.parse_command("running|7|ann|60|a | b\nPENDING|8|bob||wait\nfailed|6|ann|1|x\nfailed|5|ann|1|y\nnonsense\n")
        self.assertEqual(q["running"], [dict(id="7", name="a | b", user="ann", age=60, note="")])
        self.assertEqual(q["waiting"], [dict(id="8", name="wait", user="bob", age=None, note="")])
        self.assertEqual((q["done"], q["failed"]), (None, 2))

    def test_names_cannot_steer_the_terminal(self):
        q = Q.parse_command("running|1|ann|1|\x1b[2Jevil\x07\n")
        self.assertEqual(q["running"][0]["name"], "[2Jevil")


class Watch(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = tmp.name

    def file(self, path, text=""):
        path = os.path.join(self.root, path)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            f.write(text)
        os.chmod(path, 0o755)

    def test_folder(self):
        self.assertIsNone(Q.folder(self.root))
        self.file("running/010_a.sh", "#!/bin/sh\n# project: x\n# title: First · job\ntrue\n")
        self.file("pending/030_c.sh", "\n" * 30 + "# title: too far down\n")
        self.file("pending/020_b.sh")
        self.file("pending/.hidden")
        self.file("failed/001.sh")
        os.makedirs(os.path.join(self.root, "pending/notes"))
        os.mkfifo(os.path.join(self.root, "pending/pipe"))  # reading it would block for ever
        q = Q.folder(self.root, time.time() + 100)
        self.assertEqual((q["running"][0]["id"], q["running"][0]["name"]), ("010", "First · job"))
        self.assertAlmostEqual(q["running"][0]["age"], 100, delta=5)
        self.assertEqual(q["running"][0]["user"], Q.username(os.getuid()))
        self.assertEqual(names(q["waiting"]), ["020_b", "030_c"])
        self.assertEqual((q["done"], q["failed"]), (None, 1))

    def test_specs(self):
        for bad in ("", "slurm", "folder:", "command: "):
            with self.assertRaises(ValueError):
                Q.QueueWatch(bad)
        w = Q.QueueWatch("off")
        w.start()
        w.join(2)
        self.assertFalse(w.is_alive())
        self.assertIsNone(w.data)

    def test_thread_and_pause(self):
        self.file("n", "")
        w = Q.QueueWatch(f"command:echo x >> '{self.root}/n'; echo 'running|1|ann|5|job'", every=.02)
        w.start()
        lines = lambda: os.path.getsize(os.path.join(self.root, "n")) // 2
        end = time.time() + 5
        while lines() < 3 and time.time() < end:
            time.sleep(.02)
        self.assertEqual(names(w.data["running"]), ["job"])
        w.seen = False
        time.sleep(.4)
        n = lines()
        time.sleep(.4)
        self.assertEqual(lines(), n)

    def test_last_answer_survives_a_hiccup(self):
        w = Q.QueueWatch("command:x")
        with mock.patch.object(w, "look", side_effect=["good", None, None, None]):
            seen = [w.poll() or w.data for _ in range(4)]
        self.assertEqual(seen, ["good", "good", "good", None])

    def test_run_never_hangs_or_floods(self):
        t = time.monotonic()
        self.assertEqual(Q.run("sleep 30 & sleep 30", timeout=.2)[1], "")  # also ends the child that holds the pipe
        self.assertEqual(Q.run("cat")[1], "")  # stdin is empty
        self.assertEqual(len(Q.run("seq 100000", limit=1000)[1].splitlines()), 277)  # 1..277 are complete
        self.assertIsNone(Q.run(["/nonexistent"]))
        self.assertLess(time.monotonic() - t, 5)

    def auto(self, **env):
        with mock.patch.dict(os.environ, dict(PATH=self.root + ":/usr/bin:/bin", TS_SOCKET=self.root + "/sock", **env)), \
             mock.patch.object(shutil, "which", lambda c: os.path.exists(f"{self.root}/{c}")):
            return Q.QueueWatch("auto").look()

    def test_detection(self):
        self.assertIsNone(self.auto())
        self.file("tsp", "#!/bin/sh\necho 'ID   State      Output'\n")
        self.assertIsNone(self.auto())  # no server yet, and we do not start one
        self.file("sock")
        self.assertIsNone(self.auto())  # a leftover file
        os.unlink(self.root + "/sock")
        server = socket.socket(socket.AF_UNIX)
        self.addCleanup(server.close)
        server.bind(self.root + "/sock")
        server.listen(50)
        self.assertEqual(self.auto()["source"], "task-spooler")
        self.file("bjobs", "#!/bin/sh\necho 'No unfinished job found' >&2\nexit 255\n")
        self.assertEqual(self.auto()["source"], "LSF")
        self.file("qstat", f"#!/bin/sh\n[ $1 = -f ] || exit 2\ncat <<'X'\n{Parsers.PBS}\nX\n")
        self.assertEqual(self.auto()["source"], "PBS")
        self.file("qstat", f"#!/bin/sh\n[ $1 = -xml ] || exit 2\ncat <<'X'\n{Parsers.SGE}\nX\n")
        self.assertEqual(self.auto()["source"], "Grid Engine")
        self.file("squeue", "#!/bin/sh\necho 'cannot contact controller' >&2; exit 1\n")
        self.assertEqual(self.auto()["source"], "Grid Engine")  # Slurm is installed but not in use
        self.file("squeue", "#!/bin/sh\n[ $SLURM_TIME_FORMAT = standard ] && echo '9|RUNNING|ann|0:10|N/A|n1|j'\n")
        self.assertEqual(self.auto()["source"], "Slurm")


if __name__ == "__main__":
    unittest.main()
