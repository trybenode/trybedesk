"""Adds PLANNER=openai to an existing TrybeDesk repo. Safe to run twice. Run from the repo root."""
import pathlib
import sys

planners = pathlib.Path("src/trybedesk/planners.py")
cli = pathlib.Path("src/trybedesk/cli.py")
ok = True

text = planners.read_text()
if "planners_openai" in text:
    print("planners.py: already patched")
else:
    old = "    return AnthropicPlanner(model=model, max_steps=max_steps)"
    new = ('    if name == "openai":\n'
           "        from .planners_openai import OpenAICompatPlanner\n\n"
           "        return OpenAICompatPlanner.from_env(max_steps)\n" + old)
    if old in text:
        planners.write_text(text.replace(old, new, 1))
        print("planners.py: patched")
    else:
        print("planners.py: could not find the make_planner return line. Add the 3 lines by hand (see SETUP).")
        ok = False

text = cli.read_text()
old = 'choices=["anthropic", "scripted"]'
new = 'choices=["anthropic", "openai", "scripted"]'
if new in text:
    print("cli.py: already patched")
elif old in text:
    cli.write_text(text.replace(old, new))
    print("cli.py: patched")
else:
    print("cli.py: could not find the --planner choices. Add \"openai\" to each by hand (see SETUP).")
    ok = False
sys.exit(0 if ok else 1)
