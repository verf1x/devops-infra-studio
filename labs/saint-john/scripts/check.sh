#!/bin/sh
set -eu
set -o pipefail
cd /lab-data || exit 2
journal=logs/events.log
reference=original/events.log
initial=original/initial
result=0

criterion() {
    if [ "$1" = yes ]; then
        echo "[+] $2"
    else
        echo "[-] $2"
        result=1
    fi
}

[ -r "$reference" ] && [ -r "$initial" ] || exit 2
before=$(stat -c %s "$reference") || exit 2
sleep 2
after=$(stat -c %s "$reference") || exit 2

same=no
if [ ! -L logs ] && [ ! -L "$journal" ] && [ -f "$journal" ] && [ "$journal" -ef "$reference" ]; then
    same=yes
fi
criterion "$same" "Сохранён исходный файл."
bytes=$(stat -c %s "$initial") || exit 2
intact=no
expected=$(sha256sum < "$initial") || exit 2
actual=$(head -c "$bytes" "$reference" | sha256sum) || exit 2
if [ "$same" = yes ] && [ "$actual" = "$expected" ]; then
    intact=yes
fi
criterion "$intact" "Сохранены начальные записи."
stable=no
[ "$before" = "$after" ] && stable=yes
criterion "$stable" "Размер журнала стабилен в течение двух секунд."
stopped=no
[ -f original/stopped ] && stopped=yes
criterion "$stopped" "Учебный процесс завершён."
if [ "$result" = 0 ]; then
    echo "Зачёт."
else
    echo "Нет зачёта."
fi
exit "$result"
