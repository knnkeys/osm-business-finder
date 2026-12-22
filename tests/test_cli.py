import json

import pytest
from openpyxl import load_workbook

from osm_business_finder import cli
from osm_business_finder.clients import OverpassClient


@pytest.fixture
def fake_overpass(monkeypatch, sample_elements):
    monkeypatch.setattr(OverpassClient, "run", lambda self, q: sample_elements)


def test_show_query_no_network(capsys):
    assert cli.main(["--coords", "37.76,30.55", "-r", "2", "-c", "Kafe,kuaför", "-t", "craft=*", "--show-query"]) == 0
    out = capsys.readouterr().out
    assert 'nwr["amenity"="cafe"](around:2000' in out and 'nwr["shop"="hairdresser"]' in out and 'nwr["craft"]' in out


def test_category_names_tr_en():
    assert cli.resolve_categories(["KUAFÖR / BERBER", "pharmacy", "Eczane", "all"], "tr") == \
        ["hairdresser", "pharmacy", "pharmacy", "all"]
    with pytest.raises(cli.QueryError):
        cli.resolve_categories(["uzay gemisi"], "tr")


def test_list_categories(capsys):
    assert cli.main(["--list-categories", "--lang", "en"]) == 0
    assert "hairdresser" in capsys.readouterr().out


def test_errors_exit_1(capsys):
    assert cli.main(["--coords", "37,30", "-r", "100", "-c", "cafe"]) == 1          # radius limit
    assert cli.main(["--coords", "37,30", "-c", "cafe", "-f", "xlsx"]) == 1         # binary to stdout
    assert cli.main(["--coords", "37,30", "-c", "cafe", "--only-phone", "--missing", "phone"]) == 1
    assert cli.main(["-c", "cafe", "--lang", "en"]) == 1                            # no area
    assert "✗" in capsys.readouterr().err


def test_terminal_table(fake_overpass, capsys):
    assert cli.main(["--coords", "37.76,30.55", "-c", "cafe,hairdresser", "--lang", "tr"]) == 0
    cap = capsys.readouterr()
    assert "Çınar Kafe" in cap.out and "İpek Kuaför" in cap.out
    assert "3 işletme bulundu" in cap.err


def test_output_file_with_filters(fake_overpass, tmp_path, capsys):
    out = tmp_path / "r.xlsx"
    assert cli.main(["--coords", "37.76,30.55", "-c", "all", "--missing", "website,email",
                     "--columns", "phone", "--lang", "tr", "-o", str(out)]) == 0
    ws = load_workbook(out).worksheets[0]
    assert [c.value for c in ws[1]] == ["Ad", "Kategori", "Telefon"]
    assert [r[0].value for r in ws.iter_rows(min_row=2)] == ["İpek Kuaför"]


def test_stdout_json(fake_overpass, capsysbinary):
    assert cli.main(["--coords", "37.76,30.55", "-c", "cafe", "-f", "json", "--name", "cinar"]) == 0
    data = json.loads(capsysbinary.readouterr().out)
    assert [i["name"] for i in data["items"]] == ["Çınar Kafe"]


def test_wizard(fake_overpass, monkeypatch, tmp_path):
    out = tmp_path / "w.csv"
    answers = iter(["2", "37.76,30.55", "1", "cafe", "", "", "e", "", str(out)])
    monkeypatch.setattr("builtins.input", lambda prompt="": next(answers))
    assert cli.main(["--lang", "tr"]) == 0
    text = out.read_text("utf-8-sig")
    assert "Çınar Kafe" in text and "Işık" not in text      # only-phone filter applied


def test_stats_go_to_stderr(fake_overpass, capsys):
    assert cli.main(["--coords", "37.76,30.55", "-c", "cafe", "-f", "json", "--stats", "--lang", "tr"]) == 0
    cap = capsys.readouterr()
    assert json.loads(cap.out)["count"] == 3
    assert "Web sitesi" in cap.err and "33%" in cap.err


@pytest.mark.parametrize("number", [0, -3, 3, "abc"])
def test_pick_out_of_range(number):
    from osm_business_finder.clients import Place
    places = [Place(n, 0, 0, "relation", 1, "town") for n in "AB"]
    with pytest.raises(cli.QueryError):
        cli.pick_place(places, number, "tr")
    assert cli.pick_place(places, 2, "tr").name == "B"
