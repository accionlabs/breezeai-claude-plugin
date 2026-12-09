# Validator fixtures — the gate-level regression test

Two minimal `{payload, audit}` halves of one synthetic app (`DEMO0001` in repo
`demo-unit-assign`), shaped exactly as the adapter now instructs:

- `half_human.json` — human persona; `audit.declaredFields[]` = screen fields only,
  `audit.filesRead[]` = `MAPL`/`MSCR`/`MFID`/`MCAP`/`.js` only.
- `half_system.json` — `System` persona; `declaredFields[]` = `MFLT`/`MWRT` columns only,
  `filesRead[]` = `MAPL`/`MFLT`/`MWRT`/`.java` only.

Both demonstrate the three gate-level rules the skill got wrong before: the **audit is scoped per
half** (the gates read the `audit` in the same file), `apis[].request`/`response` are **JSON
strings**, and a `step` carries **no `description`** (step context sits in the first action).

Run every subcommand against both halves — all must exit 0:

```bash
V=skills/generate-functional-from-metadata/validators/validate.py
for H in skills/generate-functional-from-metadata/fixtures/half_*.json; do
  for C in schema rule-a forbidden persona field-coverage citation-completeness descriptions atomicity path-linked; do
    python3 "$V" $C < "$H" > /dev/null || echo "FAIL $C $H"
  done
  python3 "$V" citations --repo-name demo-unit-assign < "$H" > /dev/null || echo "FAIL citations $H"
done
```

`atomicity` is advisory: it warns on the human half's submit/cancel action carrying `apis[]`, and
skips the System half entirely. It never fails the run.

Counter-examples (each must FAIL, exit 2): merge the two `audit` objects into one shared union and
`field-coverage` + `citation-completeness` break on BOTH halves; make an `apis[].request` an object,
or add a `description` to a step, and `schema` breaks.
