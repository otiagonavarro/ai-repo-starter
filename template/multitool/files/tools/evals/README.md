# Evals das skills

Hooks garantem o determinístico; isto mede o probabilístico: se as skills disparam quando devem (e só quando devem).

```bash
python3 tools/evals/trigger_accuracy.py                 # Claude Code (claude -p, plan mode)
python3 tools/evals/trigger_accuracy.py --cli cursor    # Cursor Agent CLI (CURSOR_AGENT_BIN)
```

Cada caso de `cases.json` tem `prompt`, `expected_skill` e `should_trigger`. Inclua casos negativos parecidos com os positivos: são eles que pegam `description` ampla demais. Rode depois de mudar a `description` de uma skill. Custa uma chamada de modelo por caso.
