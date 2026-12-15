### The launcher refuses an interpreter that is not a Python 3

`scripts/python` accepted any interpreter that answered `-V` and exited 0. A
Python 2 does exactly that, so on a host with no `python3` and a Python 2 as
`python`, both suites were exec'd under Python 2 and died on f-strings and
annotations — the launcher's own "install Python 3, exit 127" contract never
fired, and the operator saw a SyntaxError from the suite instead of a message
about the interpreter. The probe is now a Python-3 construct
(`sys.version_info >= (3,8)`), which a Python 2 answers with a non-zero exit,
so the same PATH now gets the install message.
