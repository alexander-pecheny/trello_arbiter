#!/usr/bin/env python
# -*- coding: utf-8 -*-
import sys
import os
import json
import toml
import argparse
import re
import requests
import pyexcel
from chgksuite.composer import parse_4s, RedditExporter
from chgksuite.common import DefaultNamespace, get_source_dirs

API = "https://trello.com/1"
SEPARATOR = "-" * 62
APPEAL_MARK = "Апелляция: "
STUB = """# Текст вопроса

{question}

# Текст апелляции

{appeal}

# Вердикт
"""

dummy = DefaultNamespace()
sourcedir, resourcedir = get_source_dirs()
dummy.labels_file = os.path.join(resourcedir, "labels_ru.toml")
exporter = RedditExporter([], dummy, {})


def reddit_format_question(question):
    return exporter.reddit_format_question(question)


def download_appeals_csv(tournament_id, filename):
    req = requests.get(
        "https://rating.chgk.info"
        "/synch.php?download_data=download_appeals_text"
        "&format=csv&tournament_id={}".format(tournament_id)
    )
    if req.status_code != 200:
        sys.stderr.write("Requests error: {} {}\n".format(req.status_code, req.text))
        return False
    if "<html" in req.text:
        sys.stderr.write(
            f"Html output instead of text (possibly no appeals for {tournament_id})\n"
        )
        return False
    with open(filename, "wb") as f:
        f.write(req.content)
    return True


def parse_appeal_header(header):
    res = {}
    res["appeal_id"] = int(re.search("ID: ([0-9]+)", header).group(1))
    res["appeal_type"] = re.search("Тип: (.)", header).group(1)
    res["question_number"] = int(re.search("Вопрос №([0-9]+)", header).group(1))
    if res["appeal_type"] == "A":
        res["appeal_answer"] = re.search("Ответ: (.+),Статус", header).group(1)
    return res


def parse_single_appeal(content, packet):
    index = content.index(APPEAL_MARK)
    header = content[:index]
    appeal_text = content[index + len(APPEAL_MARK) :]
    result = parse_appeal_header(header)
    result["appeal_text"] = appeal_text.replace("\n", "\n\n")
    result["question_text"] = packet.get(result["question_number"], "")
    return result


def parse_appeals_text(filename, packet):
    with open(filename) as f:
        content = f.read()
    sp = content.split(SEPARATOR)
    sp = [x for x in sp if x]
    return [parse_single_appeal(x, packet) for x in sp]


def wrap_packet(packet):
    return {
        int(x[1]["number"]): reddit_format_question(x[1])
        .replace(">!", "")
        .replace("!<", "")
        for x in packet
        if x[0] == "Question"
    }


def format_appeal(appeal):
    header = "Апелляция {aid} (вопрос {qid}, {zachet})".format(
        aid=appeal["appeal_id"],
        qid=appeal["question_number"],
        zachet="снятие"
        if "appeal_answer" not in appeal
        else "зачёт «{}»".format(appeal["appeal_answer"]),
    )
    text = STUB.format(
        question=appeal.get("question_text", ""), appeal=appeal["appeal_text"]
    )
    return {"header": header, "text": text, "appeal_id": appeal["appeal_id"]}


def get_int_from_name(name):
    re_ = re.search("[0-9]+", name)
    if re_:
        return int(re_.group(0))


def load_board(args, trello_json):
    req = requests.get(
        "{}/boards/{}".format(API, args.board_id), params=trello_json["params"]
    )
    assert req.status_code == 200
    board = req.json()
    return board


def upload_to_trello(args, appeals, trello_json):
    board = load_board(args, trello_json)
    open_lists = list(filter(lambda l: not l["closed"], board["lists"]))
    target_list_search = [x for x in open_lists if args.list_name in x["name"]]
    target_list_id = target_list_search[0]["id"]
    cards = [c for c in board["cards"] if c["idList"] == target_list_id]
    names = [c["name"] for c in cards]
    existing_ids = [get_int_from_name(n) for n in names if get_int_from_name(n)]
    appeals_ = [a for a in appeals if a["appeal_id"] not in existing_ids]
    if not appeals_:
        print("no new appeals to upload")
    for appeal in appeals_:
        print(f"uploading appeal {appeal['appeal_id']}...")
        requests.post(
            "{}/lists/{}/cards".format(API, target_list_id),
            {
                "key": trello_json["params"]["key"],
                "token": trello_json["params"]["token"],
                "desc": appeal["text"],
                "name": appeal["header"],
            },
        )


def trello_load():
    with open(".trello_token") as f:
        token = f.read().strip()
    with open("trello.json") as f:
        trello_json = json.load(f)
    trello_json["params"]["token"] = token
    return trello_json


def parse_appeal_from_card(card):
    result = {}
    parsed_name = re.search("Апелляция ([0-9]+) \(вопрос ([0-9]+)", card["name"])
    if not parsed_name:
        print("couldn't parse card {}".format(card["name"]))
        return
    result["appeal_id"] = int(parsed_name.group(1))
    result["question_number"] = int(parsed_name.group(2))
    if "зачёт" in card["name"]:
        result["appeal_type"] = "A"
        try:
            result["appeal_answer"] = re.search("зачёт «(.+?)»", card["name"]).group(1)
        except (TypeError, AttributeError):
            print("couldn't parse card {}".format(card["name"]))
            return
    else:
        result["appeal_answer"] = ""
        result["appeal_type"] = "R"
    try:
        result["verdict"] = card["desc"].split("# Вердикт\n")[1].strip()
    except IndexError:
        print("couldn't parse card {}".format(card["name"]))
        return
    if (
        "Вердикт: зачесть" in result["verdict"]
        or "Вердикт: принять" in result["verdict"]
    ):
        result["verdict_short"] = "A"
    elif "Вердикт: отклонить" in result["verdict"]:
        result["verdict_short"] = "D"
    else:
        result["verdict_short"] = ""
    return result


def to_xlsx_row(parsed_card_appeal):
    return [
        parsed_card_appeal["appeal_id"],
        parsed_card_appeal["appeal_type"],
        parsed_card_appeal["question_number"],
        parsed_card_appeal["appeal_answer"],
        parsed_card_appeal["verdict_short"],
        parsed_card_appeal["verdict"],
    ]


def download_verdicts(args, appeals, trello_json):
    board = load_board(args, trello_json)
    appeal_ids = {x["appeal_id"] for x in appeals}
    cards = [
        c
        for c in board["cards"]
        if get_int_from_name(c["name"]) in appeal_ids
        and not c["closed"]
        and "ШАБЛОН" not in c["name"]
    ]
    parsed_appeals = [
        parse_appeal_from_card(card) for card in cards if parse_appeal_from_card(card)
    ]
    header = [" ID", "Тип", "№", "Ответ", "Статус", "Комментарий"]
    to_xlsx = [header] + [to_xlsx_row(appeal) for appeal in parsed_appeals]
    xlsx_fn = "tournament-appeals-{}.xlsx".format(args.tournament_id)
    pyexcel.save_as(dest_file_name=xlsx_fn, array=to_xlsx)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--tournament_id", "-t")
    parser.add_argument("--board_id", "-b")
    parser.add_argument("--config", "-c")
    parser.add_argument("--list_name", "-l")
    parser.add_argument("--debug", action="store_true")
    parser.add_argument("--appeal_id_range", "-ai")
    parser.add_argument("--redo", action="store_true")
    parser.add_argument("--packet", "-p")
    parser.add_argument("--verdicts", "-v", action="store_true")
    args = parser.parse_args()

    if args.config:
        with open(args.config, "r", encoding="utf8") as f:
            config = toml.loads(f.read())
        for key in config:
            setattr(args, key, config[key])

    assert bool(args.tournament_id)
    assert bool(args.board_id)

    assert bool(args.packet)
    assert bool(args.list_name)

    if "-" in (args.appeal_id_range or ""):
        aid_from, aid_to = list(map(int, args.appeal_id_range.split("-")))
    elif args.appeal_id_range:
        aid_from = int(args.appeal_id_range)
        aid_to = aid_from

    appeals_filenames = []
    for tournament_id in args.tournament_id.split(","):
        filename = "tournament-appeals-{}.txt".format(tournament_id)
        if args.redo or not os.path.isfile(filename):
            success = download_appeals_csv(tournament_id, filename)
            if success:
                appeals_filenames.append(filename)

    cwd = os.getcwd()
    os.chdir(os.path.dirname(os.path.abspath(args.packet)))
    with open(args.packet) as f:
        packet = wrap_packet(parse_4s(f.read()))
    os.chdir(cwd)
    appeals = []
    for filename in appeals_filenames:
        appeals.extend(parse_appeals_text(filename, packet))
    if args.appeal_id_range:
        filtered_appeals = [a for a in appeals if aid_from <= a["appeal_id"] <= aid_to]
    else:
        filtered_appeals = appeals

    formatted_appeals = [format_appeal(a) for a in filtered_appeals]

    with open("{}-{}.txt".format(args.tournament_id, args.appeal_id_range), "w") as f:
        f.write(
            "\n\n---\n\n".join(
                "{}\n\n{}".format(a["header"], a["text"]) for a in formatted_appeals
            )
        )
    if args.verdicts and not args.debug:
        trello_json = trello_load()
        download_verdicts(args, appeals, trello_json)
        sys.exit(0)
    if not args.verdicts and not args.debug:
        trello_json = trello_load()
        upload_to_trello(args, formatted_appeals, trello_json)


if __name__ == "__main__":
    main()
