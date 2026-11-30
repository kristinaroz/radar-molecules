#!/bin/sh
# Переносит данные всех трёх досье на сайт (ручные данные + оценки P·D·M, с журналом правок)
python data_import/apply.py HMPL-306 data_import/hmpl306_manual.csv data_import/hmpl306_evidence.csv
python data_import/apply.py 9MW2821 data_import/9mw2821_manual.csv data_import/9mw2821_evidence.csv
python data_import/apply.py dalpiciclib data_import/dalpiciclib_manual.csv data_import/dalpiciclib_evidence.csv
