# Эталонная проверка

[Разбор инцидента](mechanism.md). В корне репозитория на запущенном стенде выполните

```bash
bash labs/nginx-502/solution/solve.sh
bash lab.sh check nginx-502
bash lab.sh check nginx-502
```

Обе проверки должны завершиться с кодом 0. Для новой попытки выполните `bash lab.sh reset nginx-502`.
