"""The skf command and the shared runtime functions in src/skf/."""

import contextlib
import io
import os
import shlex
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from . import ROOT  # noqa: F401  (puts src/ on sys.path)
from skf import cli, containers, labs, results

LAB_CONF = """LAB_DESCRIPTION="t"

pc_a1[0]="lan"
pc_a1[image]="kathara/base"

server[0]="dmz"
proxy[0]="dmz"
attacker[0]="att"
zombie_1[0]="att"
r1[0]="lan"
r1[sysctl]="net.ipv4.ip_forward=1"
"""
ADDRESSES = {
    "pc_a1": "10.0.1.10/24",
    "server": "10.0.2.10/24",
    "proxy": "10.0.2.20/24",
    "attacker": "10.0.3.10/24",
    "zombie_1": "10.0.3.11/24",
    "r1": "10.0.1.1/24",
}


def make_lab(root: Path, roles: str | None) -> Path:
    lab = root / "lab"
    lab.mkdir()
    (lab / "lab.conf").write_text(LAB_CONF)
    for node, address in ADDRESSES.items():
        (lab / f"{node}.startup").write_text(f"ip address add {address} dev eth0\nip address add 9.9.9.9/32 dev lo\n")
    if roles is not None:
        (lab / "roles.conf").write_text(roles)
    return lab


def resolve(*argv: str) -> dict[str, str]:
    output = io.StringIO()
    with contextlib.redirect_stdout(output):
        status = labs.main(["resolve", *argv])
    assert status == 0, output.getvalue()
    return {key: (shlex.split(value) or [""])[0] for key, value in
            (line.split("=", 1) for line in output.getvalue().splitlines())}


class LabsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_read_lab(self):
        info = labs.read_lab(make_lab(self.root, "# node role...\nproxy proxy\nserver server\n"))
        self.assertEqual(info.nodes, ["pc_a1", "server", "proxy", "attacker", "zombie_1", "r1"])
        self.assertEqual(info.addresses["server"], "10.0.2.10")  # first eth address, not the loopback
        self.assertEqual(info.roles, {"proxy": ["proxy"], "server": ["server"]})

    def test_defaults_from_roles(self):
        info = labs.read_lab(make_lab(self.root, "proxy proxy\nserver server\npc_a1 client\nzombie_1 zombie\n"))
        self.assertEqual(info.target(), "proxy")
        self.assertEqual(info.server(), "server")
        self.assertEqual(info.clients(), ["pc_a1"])
        self.assertEqual(info.zombies(), ["zombie_1"])

    def test_defaults_from_names_without_roles(self):
        info = labs.read_lab(make_lab(self.root, None))
        self.assertEqual(info.server(), "server")
        self.assertEqual(info.target(), "server")
        self.assertEqual(info.attacker(), "attacker")
        self.assertEqual(info.zombies(), ["zombie_1"])
        self.assertEqual(info.clients(), ["pc_a1"])

    def test_shell_resolution_for_simulate(self):
        lab = make_lab(self.root, "proxy proxy\nserver server\n")
        values = resolve(str(lab))
        self.assertEqual((values["SERVER"], values["TARGET"], values["TARGET_IP"]), ("server", "proxy", "10.0.2.20"))
        self.assertEqual((values["ZOMBIES"], values["ZOMBIE_IPS"]), ("zombie_1", "10.0.3.11"))
        explicit = resolve(str(lab), "--target", "10.0.2.10", "--clients", "pc_a1 r1")
        self.assertEqual(explicit["TARGET_IP"], "10.0.2.10")

    def test_experiment_on_a_lab_without_attacker_or_zombies(self):
        lab = make_lab(self.root, None)
        (lab / "lab.conf").write_text('pc_a1[0]="lan"\nserver[0]="lan"\n')
        errors = io.StringIO()
        with contextlib.redirect_stderr(errors), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(labs.main(["resolve", str(lab)]), 1)
        self.assertIn("is not an experiment lab", errors.getvalue())
        self.assertIn("without --mode", errors.getvalue())

    def test_target_ip_outside_the_lab_is_rejected(self):
        lab = make_lab(self.root, None)
        with contextlib.redirect_stderr(io.StringIO()), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(labs.main(["resolve", str(lab), "--target", "192.0.2.1"]), 1)

    def test_lab_hash_matches_kathara(self):
        # Value read from the lab_hash label Katharà put on a container of this lab path.
        path = "/tmp/claude-1000/-home-luke-Documenti-SK-F/afceb51c-c7d0-4adc-bc8b-3f1cdb687dcd/scratchpad/lbl/test"
        with mock.patch.object(Path, "resolve", lambda self: self):
            self.assertEqual(labs.lab_hash(Path(path)), "w1ifwzgHqVODFrdfr5n5yA")

    def test_lab_hash_drops_dashes_and_underscores_like_kathara(self):
        # The encoding of this path is U27l_mK_PJuK77idAEL0qQ: Katharà labelled its
        # containers U27lmKPJuK77idAEL0qQ, and skaf stop missed them while they ran.
        path = "/home/luke/Documenti/SK-F/labs/nuovo_lab"
        with mock.patch.object(Path, "resolve", lambda self: self):
            self.assertEqual(labs.lab_hash(Path(path)), "U27lmKPJuK77idAEL0qQ")

    def test_missing_lab(self):
        with self.assertRaises(labs.LabError):
            labs.find_lab(self.root / "nope")


class ResultsTest(unittest.TestCase):
    def test_simulations(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(results, "RESULTS_DIR", Path(tmp)):
            for number, files in ((1, ["connection_results_baseline.csv"]), (2, ["connection_results_dos.csv"])):
                folder = Path(tmp) / "dos_lab" / f"simulation_{number:04d}"
                folder.mkdir(parents=True)
                for name in files:
                    (folder / name).write_text("x\n")
            (Path(tmp) / "dos_lab" / "notes").mkdir()
            self.assertEqual(results.labs_with_results(), ["dos_lab"])
            self.assertEqual([item.number for item in results.simulations("dos_lab")], [1, 2])
            self.assertEqual(results.simulation("dos_lab").number, 2)
            self.assertEqual(list(results.simulation("dos_lab", 1).connection_csvs), ["baseline"])
            self.assertIsNone(results.simulation("dos_lab", 7))


class SpanningTreeWaitTest(unittest.TestCase):
    def lab_with_switches(self, tmp: str, text: str) -> Path:
        lab_dir = Path(tmp)
        (lab_dir / "switches.conf").write_text(text, encoding="utf-8")
        return lab_dir

    def test_switches_with_stp_are_read(self):
        with tempfile.TemporaryDirectory() as tmp:
            lab_dir = self.lab_with_switches(tmp, "# switch spanning-tree\nsw1 stp\nsw2 no-stp\n")
            self.assertEqual(containers.stp_switches(lab_dir), ["sw1"])
            self.assertTrue(containers.wait_for_spanning_tree(Path(tmp) / "none", report=lambda _: None))

    def test_waits_until_ports_settle(self):
        states = iter([
            None,  # the bridge does not exist yet
            {"eth0": "blocking", "eth1": "blocking"},  # just created: not settled
            {"eth0": "listening", "eth1": "listening"},
            {"eth0": "learning", "eth1": "blocking"},
            {"eth0": "forwarding", "eth1": "blocking"},
            {"eth0": "forwarding", "eth1": "blocking"},
        ])
        with tempfile.TemporaryDirectory() as tmp:
            lab_dir = self.lab_with_switches(tmp, "sw1 stp\n")
            with mock.patch.object(containers, "lab_containers", return_value={"sw1": "c1"}), \
                    mock.patch.object(containers, "port_states", side_effect=lambda _: next(states)), \
                    mock.patch.object(containers.time, "sleep"):
                messages: list[str] = []
                self.assertTrue(containers.wait_for_spanning_tree(lab_dir, report=messages.append))
        self.assertIn("converged", messages[-1])
        self.assertEqual(sum("starting" in message for message in messages), 4)

    def test_gives_up_after_the_timeout(self):
        with tempfile.TemporaryDirectory() as tmp:
            lab_dir = self.lab_with_switches(tmp, "sw1 stp\n")
            with mock.patch.object(containers, "lab_containers", return_value={"sw1": "c1"}), \
                    mock.patch.object(containers, "port_states", return_value={"eth0": "listening"}), \
                    mock.patch.object(containers.time, "sleep"), \
                    mock.patch.object(containers.time, "monotonic", side_effect=[0, 0, 200]):
                messages: list[str] = []
                self.assertFalse(containers.wait_for_spanning_tree(lab_dir, timeout=120, report=messages.append))
        self.assertIn("still converging", messages[-1])


class CliTest(unittest.TestCase):
    def run_cli(self, *argv: str) -> tuple[int, str]:
        output = io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
            status = cli.main(list(argv))
        return status, output.getvalue()

    def test_validate(self):
        status, output = self.run_cli("validate", "mitigation")
        self.assertEqual(status, 0, output)
        status, output = self.run_cli("validate", "does_not_exist")
        self.assertEqual(status, 1)
        self.assertIn("not found", output)

    def test_generate(self):
        with tempfile.TemporaryDirectory() as tmp:
            status, output = self.run_cli("generate", "Test1", "-o", tmp)
            self.assertEqual(status, 0, output)
            self.assertTrue((Path(tmp) / "test" / "lab.conf").is_file())
            status, _ = self.run_cli("generate", "Test1", "-o", tmp)
            self.assertEqual(status, 1)  # exists, no --force

    def test_run_rejects_an_unknown_lab(self):
        status, output = self.run_cli("run", "/nonexistent/lab")
        self.assertEqual(status, 1)
        self.assertIn("neither a generated lab", output)

    def test_lab_from_a_lab_file(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(cli, "LABS_DIR", Path(tmp)), \
                mock.patch.object(labs, "LABS_DIR", Path(tmp)):
            output = io.StringIO()
            with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
                self.assertIsNone(cli.lab_from_argument("configs/Test1.yml", generate_missing=False))
            self.assertIn("has not been generated yet", output.getvalue())
            with contextlib.redirect_stdout(io.StringIO()):
                lab_dir = cli.lab_from_argument("Test1", generate_missing=True)  # config name, lab.name is "test"
            self.assertEqual(lab_dir, (Path(tmp) / "test").resolve())
            self.assertTrue((lab_dir / "lab.conf").is_file())

    def test_run_regenerates_a_lab_older_than_its_file(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(cli, "LABS_DIR", Path(tmp)), \
                mock.patch.object(labs, "LABS_DIR", Path(tmp)):
            with contextlib.redirect_stdout(io.StringIO()):
                lab_dir = cli.lab_from_argument("Test1", generate_missing=True)
            conf = lab_dir / "lab.conf"
            conf.write_text("# stale\n", encoding="utf-8")
            os.utime(conf, (1, 1))  # generated long before the YAML changed

            # skaf stop: the lab as it is, nothing regenerated.
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(cli.lab_from_argument("Test1", generate_missing=False), lab_dir)
            self.assertEqual(conf.read_text(encoding="utf-8"), "# stale\n")

            # skaf run on a running lab: left alone, with a warning.
            output = io.StringIO()
            with mock.patch.object(cli, "is_running", return_value=True), contextlib.redirect_stdout(output):
                self.assertEqual(cli.lab_from_argument("Test1", generate_missing=True), lab_dir)
            self.assertIn("the lab is running", output.getvalue())
            self.assertEqual(conf.read_text(encoding="utf-8"), "# stale\n")

            # skaf run on a stopped lab: generated again from the YAML.
            output = io.StringIO()
            with mock.patch.object(cli, "is_running", return_value=False), contextlib.redirect_stdout(output):
                self.assertEqual(cli.lab_from_argument("Test1", generate_missing=True), lab_dir)
            self.assertIn("generating it again", output.getvalue())
            self.assertNotIn("# stale", conf.read_text(encoding="utf-8"))

            # Up to date: used as it is.
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                cli.lab_from_argument("Test1", generate_missing=True)
            self.assertEqual(output.getvalue(), "")

    def test_capture_networks(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "lab.conf").write_text('a[0]="x"\nwireshark[0]="lan"\nwireshark[1]="dmz"\nwireshark[image]="w"\n')
            self.assertEqual(cli.capture_networks(Path(tmp)), ["lan", "dmz"])

    def test_results_without_simulations(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(results, "RESULTS_DIR", Path(tmp)):
            status, output = self.run_cli("results", "dos_lab")
            self.assertEqual(status, 1)
            self.assertIn("no simulations", output)


if __name__ == "__main__":
    unittest.main()
