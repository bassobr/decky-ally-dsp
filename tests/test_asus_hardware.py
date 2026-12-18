import os

from allydsp import asus_fetch, hardware

API = {"Result": {"Obj": [{"Name": "Audio", "Files": [
    {"Title": "Dolby Atmos driver", "Version": "V10.1226.518.54", "ReleaseDate": "2026/01/16",
     "DownloadUrl": {"Global": "/pub/ASUS/old.exe", "China": None}, "sha256": "AB" * 32, "FileSize": "10.33 MB"},
    {"Title": "Dolby Atmos driver", "Version": "V11.130.1340.46", "ReleaseDate": "2026/02/25",
     "DownloadUrl": {"Global": "/pub/ASUS/new.exe"}, "sha256": "CD" * 32, "FileSize": "10.33 MB"},
    {"Title": "Realtek Audio Driver", "Version": "V6", "ReleaseDate": "2026/03/01", "DownloadUrl": {"Global": "/x.exe"}},
]}]}}


def test_parse_api_picks_newest_dolby_entry():
    pick = asus_fetch.parse_api(API, "https://dlcdnets.asus.com")
    assert pick["version"] == "V11.130.1340.46"
    assert pick["url"] == "https://dlcdnets.asus.com/pub/ASUS/new.exe"
    assert pick["sha256"] == "cd" * 32
    assert asus_fetch.parse_api({"Result": {}}, "x") is None


def test_find_7z_offset_across_chunk_boundary(tmp_path):
    p = tmp_path / "blob.bin"
    data = b"A" * 1000 + asus_fetch.SIG_7Z + b"B" * 100
    p.write_bytes(data)
    assert asus_fetch.find_7z_offset(str(p), chunk=64) == 1000
    assert asus_fetch.find_7z_offset(str(p), chunk=1003) == 1000  # signature split at the chunk edge
    (tmp_path / "none.bin").write_bytes(b"Z" * 5000)
    assert asus_fetch.find_7z_offset(str(tmp_path / "none.bin"), chunk=64) is None


def test_select_paths():
    entries = ["ext/x v1/dax3_ext_rtk.inf", "ext/x v1/DEV_0294_SUBSYS_10431384_PCI_SUBSYS_13841043.xml",
               "ext/x v1/DEV_0294_SUBSYS_10431384_settings.xml", "ext/x v1/DEV_0294_SUBSYS_10431394_PCI.xml"]
    sel = asus_fetch.select_paths(entries, "0294", "10431384")
    assert sel["xml"].endswith("13841043.xml") and sel["inf"].endswith("dax3_ext_rtk.inf")
    assert asus_fetch.select_paths(entries, "0287", "10431384")["xml"] is None


def test_codec_header_parse():
    head = "Codec: Realtek ALC294\nAddress: 0\nVendor Id: 0x10ec0294\nSubsystem Id: 0x10431384\n"
    assert hardware.parse_codec_header(head) == {"codec": "Realtek ALC294", "vendor_id": "10ec0294", "ssid": "10431384"}
    assert hardware.parse_codec_header("Codec: x\n") is None


DUMP = [
    {"id": 68, "type": "PipeWire:Interface:Node", "info": {"props": {"media.class": "Audio/Sink",
        "node.name": "alsa_loopback_device.alsa_output.pci-0000_64_00.6.analog-stereo"}}},
    {"id": 69, "type": "PipeWire:Interface:Node", "info": {"props": {"media.class": "Audio/Sink",
        "node.name": "alsa_output.pci-0000_64_00.6.analog-stereo", "node.description": "Ryzen HD Audio",
        "alsa.card_name": "HD-Audio Generic"}}},
    {"id": 64, "type": "PipeWire:Interface:Device", "info": {"props": {"device.api": "alsa",
        "device.name": "alsa_card.pci-0000_64_00.6"}, "params": {
        "EnumRoute": [{"name": "analog-output-speaker"}, {"name": "analog-output-headphones"}],
        "Route": [{"direction": "Input", "name": "analog-input-internal-mic"},
                  {"direction": "Output", "name": "analog-output-headphones", "description": "Headphones", "available": "yes"}]}}},
    {"id": 90, "type": "PipeWire:Interface:Node", "info": {"props": {"node.name": "effect_input.ally_dsp"}}},
]


def test_pw_dump_helpers():
    sink = hardware.find_speaker_sink(DUMP)
    assert sink["name"] == "alsa_output.pci-0000_64_00.6.analog-stereo" and sink["id"] == 69
    route = hardware.output_route(DUMP)
    assert route["name"] == "analog-output-headphones" and hardware.headphones_active(route)
    assert hardware.filter_node_present(DUMP)
    assert not hardware.filter_node_present(DUMP[:-1])


LSP_MANIFEST = """@prefix lv2:  <http://lv2plug.in/ns/lv2core#> .
@prefix plug: <http://lsp-plug.in/plugins/lv2/> .

plug:para_equalizer_x16_lr
\ta lv2:Plugin ;
\tlv2:binary <lsp-plugins-lv2.so> .
plug:limiter_stereo
\ta lv2:Plugin .
plug:not_on_disk
\ta lv2:Plugin .
"""


def _bundle(tmp_path, with_lib=True):
    b = tmp_path / "lsp-plugins.lv2"
    b.mkdir()
    (b / "manifest.ttl").write_text(LSP_MANIFEST)
    for name in ("para_equalizer_x16_lr", "limiter_stereo"):
        (b / f"{name}.ttl").write_text("")
    if with_lib:
        (b / "lsp-plugins-lv2.so").write_bytes(b"")
    return str(tmp_path)


def test_bundle_uris_reads_manifest(tmp_path):
    base = "http://lsp-plug.in/plugins/lv2/"
    assert hardware.bundle_uris(_bundle(tmp_path)) == {base + "para_equalizer_x16_lr", base + "limiter_stereo"}
    assert hardware.bundle_uris(str(tmp_path / "nope")) == set()


def test_bundle_uris_needs_library(tmp_path):
    assert hardware.bundle_uris(_bundle(tmp_path, with_lib=False)) == set()


def _fake_run(responses, calls):
    def run(cmd, timeout=60, env=None, **_):
        name = "lv2ls" if cmd[0] == "lv2ls" else "lilv"
        calls.append((name, env.get("LV2_PATH")))
        return responses[name]
    return run


def test_lv2_check_uses_lilv_when_lv2ls_missing(monkeypatch, tmp_path):
    # SteamOS 3.9: lilv 0.28 without lv2ls (issue #19).
    from allydsp.util import Result
    calls = []
    out = "\n".join(hardware.LSP_URIS) + "\n"
    monkeypatch.setattr(hardware, "run", _fake_run({"lv2ls": Result(127, "", "not found"), "lilv": Result(0, out, "")}, calls))
    r = hardware.lv2_check(str(tmp_path))
    assert r["ok"] and r["method"] == "lilv" and r["missing"] == []
    assert r["attempts"]["lv2ls"].startswith("rc=127")
    assert [c[0] for c in calls] == ["lv2ls", "lilv"]
    assert all(c[1] == f"{tmp_path}:/usr/lib/lv2" for c in calls)


def test_lv2_check_prefers_lv2ls(monkeypatch, tmp_path):
    from allydsp.util import Result
    calls = []
    out = "\n".join(hardware.LSP_URIS + [hardware.CALF_SATURATOR_URI])
    monkeypatch.setattr(hardware, "run", _fake_run({"lv2ls": Result(0, out, ""), "lilv": Result(1, "", "unused")}, calls))
    r = hardware.lv2_check(str(tmp_path))
    assert r["ok"] and r["method"] == "lv2ls" and r["calf"]
    assert [c[0] for c in calls] == ["lv2ls"]


def test_lv2_check_reports_missing_plugins(monkeypatch, tmp_path):
    from allydsp.util import Result
    calls = []
    out = "\n".join(hardware.LSP_URIS[:2])
    monkeypatch.setattr(hardware, "run", _fake_run({"lv2ls": Result(127, "", ""), "lilv": Result(0, out, "")}, calls))
    r = hardware.lv2_check(str(tmp_path))
    assert not r["ok"] and r["missing"] == hardware.LSP_URIS[2:]


def test_lv2_check_falls_back_to_manifest(monkeypatch, tmp_path):
    from allydsp.util import Result
    monkeypatch.setattr(hardware, "run", _fake_run({"lv2ls": Result(127, "", ""), "lilv": Result(1, "", "OSError")}, []))
    r = hardware.lv2_check(_bundle(tmp_path))
    assert r["method"] == "manifest" and not r["ok"]
    assert hardware.LSP_URIS[0] not in r["missing"]
