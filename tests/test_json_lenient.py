"""Model answers that are valid apart from a raw tab / line break inside a string, or extra words after the JSON,
are parsed; clean answers are unchanged; broken ones still raise. No model call."""
import sys
sys.path.insert(0, ".")
import llm                                                           # noqa: E402

plan = '[{"node":"Discord: type message for 𝙽𝚘𝚘𝚍𝚕𝚎","app":"Discord","steps":["Type exactly A7A"]}]'
assert llm.parse_json(plan)[0]["app"] == "Discord"
assert llm.parse_json(plan.replace("Type exactly", "Type\texactly"))[0]["steps"] == ["Type\texactly A7A"]
assert llm.parse_json(plan.replace("Type exactly", "Type\nexactly"))[0]["steps"] == ["Type\nexactly A7A"]
assert llm.parse_json(plan + " Hope this helps [1]")[0]["node"].startswith("Discord")
assert llm.parse_json('Sure: {"action": "press", "keys": ["enter"]} done')["keys"] == ["enter"]
assert llm.parse_json('{"path": "D:\\11.22.63"}')["path"] == "D:\\11.22.63"        # old repair still works
for bad in ('[{"node": "x", ', '{"a": }', 'no json here'):
    try:
        llm.parse_json(bad)
    except ValueError:
        pass
    else:
        raise AssertionError(bad)
print("ok")
