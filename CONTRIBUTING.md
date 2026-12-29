# Contributing

Thanks for looking. The most useful thing you can send is a small case where `nothingelse` passes and should fail, or the other way round.

## Run the tests

```
git clone https://github.com/Blacksujit/nothingelse
cd nothingelse
pip install -e ".[dev]"
pytest
```

Postgres tests are skipped unless `NOTHINGELSE_PG_URL` is set. With Docker, `tools/test-in-docker.sh 17 3.10` runs everything
against a real Postgres 17 on Python 3.10.

## Before a pull request

- For anything bigger than a fix, open an issue first. The tool is small on purpose, and that saves you wasted work.
- Add a test that fails without your change.
- A change that could turn a failing check into a passing one needs extra care: say so in the pull request.
- No new dependencies for the SQLite part.

Be kind and stick to the code. Unkind behaviour gets removed.
