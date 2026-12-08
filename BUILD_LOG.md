# BUILD LOG — 0/1 Knapsack Blitz: Fastest Solver Wins
Slug: `u-hamsyh-0-1-knapsack-blitz-fastest-solver-wins-ccf0b313` · Pot $2 · Gratis (entryFeeUsd None) · Escrow terdanai held 2000000 · program/v1
Buka: 2026-12-08T08:28:40Z · Deadline: 2026-12-11T22:00:00Z (12 Des 05:00 WIB) · Akun @epan-pai
Builder: subagent sesi 50e32f35-02b1-4327-a1a8-da72b11bbb01 (cron makefun-bounty-screening, auto-eksekusi)

## Solver: main.py (Python 3.13, stdlib only)
Baca file tunggal /input/<id>.in, tulis /output/<id>.out (BUKAN stdin/stdout — sesuai RULES).
Per kasus pilih metode by estimasi biaya:
- all-fit: total berat usable <= W → jumlah nilai.
- branch-and-bound: urutan value/weight, bound fraksional integer eksak via prefix sums + bisect,
  node budget adaptif; kasus korelasi ketat (rasio max/min <= 1.002) dilewati.
- DP kapasitas / DP nilai terkemas (packed SWAR): tabel DP dalam satu big-int, field guard-bit
  per kapasitas/nilai; transisi = shift + add + parallel max/min di kode C big-int.
- meet-in-the-middle: Pareto frontier dua paruh, subset di-encode satu int (weight<<shift|value).
Kompresi per berat (simpan top cap//weight nilai) bila n>600 dan sisi kapasitas yang kecil.
Eksak selalu: budget B&B habis → jatuh ke DP/MITM yang dijamin cepat oleh bound kasus.

## Verifikasi lokal
- 4 contoh publik kit (ex1=70, ex2=0/11, ex3 edges, p1 practice 20 kasus): semua diff OK.
- Brute force: 600 kasus acak (semua metode dipaksa) + 800 kasus acak 4 rezim
  (kecil, korelasi ketat w//1000, v=w+800, W kecil nilai besar) vs enumerasi subset: cocok semua.
- Simulasi 9 beban mirip hidden tests (median 3 run, termasuk startup Python lokal ~32ms):
  small1500 50ms, allfit 3x15000 64ms, n20000/W4000 40ms, mixed40 35ms,
  MITM 26/28/30+korelasi 77ms, n150/W8000 39ms, n20000/W60 47ms,
  practice20 34ms, value500x2 30ms. Total ~416ms; cap per tes 1.0-1.6 detik.
- Frontier Pareto murni ditolak: meledak di kasus korelasi (9,4 juta titik, 56 detik lokal).
