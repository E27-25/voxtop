import os, sys, tempfile, unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from voxtop import gpu

MB = 2**20


def tree(root, files):
    for path, text in files.items():
        path = os.path.join(root, path)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            f.write(str(text) + "\n")


class Temp(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = tmp.name


class Nvidia(Temp):
    def setUp(self):
        super().setUp()
        for k, v in dict(retry_at=0, pause=60, last=(-99, ([], {})), WSL="/nonexistent").items():
            p = mock.patch.object(gpu, k, v)
            p.start()
            self.addCleanup(p.stop)
        p = mock.patch.dict(os.environ, PATH=self.root + ":/usr/bin:/bin")
        p.start()
        self.addCleanup(p.stop)

    def fake(self, cards, apps="", code=0):
        exe = os.path.join(self.root, "nvidia-smi")
        with open(exe, "w") as f:
            f.write(f"#!/bin/sh\ncase $1 in --query-gpu*) cat <<'X'\n{cards}\nX\n;; *) cat <<'X'\n{apps}\nX\n;; esac\nexit {code}\n")
        os.chmod(exe, 0o755)

    def test_cards_and_processes(self):
        self.fake("NVIDIA A100-SXM4-80GB, 97, 40000, 81920, 61, 312.55, 400.00\n"
                  "Tesla K80, [Not Supported], 11, 11441, 40, [N/A], [N/A]", "4242, 3000\n4242, 500\n77, [N/A]")
        cards, procs = gpu.nvidia()
        self.assertEqual(cards, [("A100-SXM4-80GB", 97, 40000 * MB, 81920 * MB, 61, 312.55, 400),
                                 ("Tesla K80", 0, 11 * MB, 11441 * MB, 40, 0, 0)])
        self.assertEqual(procs[4242], 3500 * MB)
        self.assertIn(77, procs)

    def test_broken_driver_is_not_asked_every_time(self):
        self.fake("NVIDIA-SMI has failed because it couldn't communicate with the NVIDIA driver.", code=9)
        self.assertEqual(gpu.nvidia(), ([], {}))
        with mock.patch.object(gpu, "nvidia_smi", side_effect=AssertionError):
            self.assertEqual(gpu.nvidia(), ([], {}))

    def test_not_installed(self):
        with mock.patch.dict(os.environ, PATH=self.root):
            self.assertIsNone(gpu.nvidia_smi("--query-gpu=name"))


class Amd(Temp):
    CARD = {"vendor": "0x1002", "device": "0x73bf", "gpu_busy_percent": 42, "mem_info_vram_used": 1000, "mem_info_vram_total": 16000,
            "hwmon/hwmon3/temp1_input": 55000, "hwmon/hwmon3/power1_average": 120000000, "hwmon/hwmon3/power1_cap": 255000000}

    def card(self, n, **more):
        files = {k: v for k, v in dict(self.CARD, **more).items() if v is not None}
        tree(self.root, {f"class/drm/card{n}/device/{k}": v for k, v in files.items()})

    def test_cards(self):
        self.card(10, product_name="Instinct MI100", **{"hwmon/hwmon3/power1_average": None, "hwmon/hwmon3/power1_input": 90000000})
        self.card(1, product_name="Radeon Pro")
        self.card(2, vendor="0x10de")
        self.card("1-DP-1")  # a connector, not a card
        cards, _ = gpu.amd(self.root, self.root)
        self.assertEqual(cards, [("Radeon Pro", 42, 1000, 16000, 55, 120, 255), ("Instinct MI100", 42, 1000, 16000, 55, 90, 255)])

    def test_sparse_card(self):
        tree(self.root, {"class/drm/card0/device/vendor": "0x1002", "class/drm/card0/device/mem_info_vram_total": 512})
        with mock.patch.object(gpu, "pci_name", return_value="AMD GPU"):
            self.assertEqual(gpu.amd(self.root, self.root)[0], [("AMD GPU", 0, 0, 512, 0, 0, 0)])

    def test_none(self):
        self.assertEqual(gpu.amd(self.root, self.root), ([], {}))

    def test_name_list(self):
        ids = os.path.join(self.root, "pci.ids")
        tree(self.root, {"pci.ids": "1001  Other\n\t73bf  Wrong\n1002  AMD/ATI\n\t73bf  Navi 21 [Radeon RX 6900 XT]\n"
                                    "\t\t1002 0e3a  Sub\n\t740f  Aldebaran\n10de  NVIDIA\n\t1234  Not this"})
        self.assertEqual([gpu.pci_name(d, ids) for d in ("73bf", "740f", "1234")], ["Radeon RX 6900 XT", "Aldebaran", "AMD GPU"])

    def test_processes(self):
        tree(self.root, {"class/kfd/kfd/proc/50/vram_1": 700, "class/kfd/kfd/proc/50/vram_2": 300, "class/kfd/kfd/proc/51/vram_1": 0})
        info = "drm-driver:\tamdgpu\ndrm-client-id:\t{}\ndrm-pdev:\t0000:03:00.0\ndrm-memory-vram:\t{} KiB"
        tree(self.root, {"60/fdinfo/3": info.format(9, 100), "60/fdinfo/4": info.format(9, 100), "60/fdinfo/5": info.format(10, 20),
                         "60/fdinfo/6": info.format(11, 5000)})
        os.makedirs(os.path.join(self.root, "60/fd"))
        for fd, to in ((3, "/dev/dri/renderD128"), (4, "/dev/dri/renderD128"), (5, "/dev/dri/card0"), (6, "/tmp/x")):
            os.symlink(to, os.path.join(self.root, f"60/fd/{fd}"))
        self.assertEqual(gpu.amd_procs(self.root, self.root), {50: 1000, 60: 120 * 1024})


if __name__ == "__main__":
    unittest.main()
