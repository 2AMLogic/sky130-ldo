# Full-LDO Iq branch ledger on the `sim/iq` deck: 20261207-iq-ledger-968

Issue #968 (DR-013 high-VIN Iq candidate). Append-only. Executed through `klt sim --backend batch` (no local fallback).
Deck: `sim/iq/testbench/tb_iq.sch` netlisted around `design/ldo_3v3in_1v8out.sch`; per point one cold-start settled transient per load
(`tran 10u 200m uic`, I_LOAD 0 then 50 mA, averaged over 199-200 ms, the Iq records' own window) with a 0 V source in series with one pin of each
branch below (`sim/bin/bias-retopo-ledger.py`). `-i(vvin)` here is the committed records' Iq up to its ~0.1 uA quantisation. All currents in uA.

Designs (candidate patches applied for netlisting only, then reverted; the schematic of record is unchanged):
- `record`: schematic of record (`R_BIAS` res_high_po W=0.42 L=1500).
- `dr013`: DR-013 candidate (`R_BIAS` res_xhigh_po W=0.42 L=211), `sim/bias-retopo/20261029-fullloop-467/candidate-R_BIAS.patch`.
- `k2h`: issue #968 candidate (`R_BIAS` res_xhigh_po W=0.35 L=370, `M_BIASN2` mult=2), `sim/bias-retopo/20261207-highvin-iq-968/candidate-k2h.patch`.

Points: the issue's four (ff/125C/3.30V, fs/125C/3.63V, ll/125C/3.30V, ll/27C/3.63V) plus tt/27C at 2.97 / 3.30 / 3.63 V (the VIN series). Rows returned: 42 of 42; failed submits: 0.

## Branch currents, `record`, no load

| branch | ff/125C/3.30V | fs/125C/3.63V | ll/125C/3.30V | ll/27C/3.63V | tt/27C/2.97V | tt/27C/3.30V | tt/27C/3.63V |
|---|---|---|---|---|---|---|---|
| reference branch, `R_BIAS` | 1.950 | 2.164 | 2.306 | 2.652 | 1.741 | 2.005 | 2.269 |
| mirror branch, `M_BIASN2` -> `M_BIASP1` | 2.082 | 2.310 | 2.446 | 2.813 | 1.821 | 2.115 | 2.412 |
| error-amplifier tail, `M_TAIL` | 3.098 | 3.476 | 3.738 | 4.381 | 2.772 | 3.274 | 3.788 |
|   `M_IN1` (FB side) | 1.503 | 1.623 | 1.831 | 2.166 | 1.371 | 1.619 | 1.872 |
|   `M_IN2` (VREF side) | 1.596 | 1.853 | 1.907 | 2.216 | 1.401 | 1.655 | 1.916 |
|   `M_IN2S` (soft-start replica) | 0.000 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000 |
| EA output branch, `M_MIRP2` -> `M_MIR2` | 1.526 | 1.652 | 1.855 | 2.195 | 1.385 | 1.638 | 1.898 |
| EA turnaround diode, `M_MIRP1` -> `M_MIR4` | 1.612 | 1.873 | 1.925 | 2.236 | 1.411 | 1.669 | 1.935 |
| current-limit reference, `M_CLP` | 0.000 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000 |
| current-limit sense replica, `M_SENSE` | 0.001 | 0.002 | 0.001 | 0.001 | 0.001 | 0.001 | 0.001 |
| thermal sense, `M_TSPS` | 0.549 | 0.614 | 0.603 | 0.737 | 0.502 | 0.578 | 0.654 |
| thermal reference, `M_TSPR` | 1.492 | 1.675 | 1.727 | 1.952 | 1.215 | 1.441 | 1.675 |
| thermal comparator VIN draw, `M_RCD1` + `M_RCD2` + `M_RCC1` + `M_RCC2` | 0.496 | 0.414 | 0.524 | 0.571 | 0.377 | 0.434 | 0.490 |
|   of which the NB-referenced tail `M_RCTAIL` (`M_RCN1` + `M_RCN2`) | 0.496 | 0.414 | 0.524 | 0.571 | 0.377 | 0.434 | 0.490 |
|   NB-referenced output sink `M_RCOS` (supplied by the unsensed `M_RCOP`) | 0.147 | 0.132 | 0.158 | 0.180 | 0.121 | 0.139 | 0.156 |
| soft-start charge, `M_SSCHG` | 0.001 | 0.000 | 0.001 | 0.000 | 0.000 | 0.000 | 0.000 |
| pass device, `M_PASS` (load + divider) | 0.579 | 0.582 | 0.681 | 0.679 | 0.577 | 0.577 | 0.578 |
| feedback divider, `R_FB_A/B/C` | 0.579 | 0.583 | 0.681 | 0.679 | 0.577 | 0.577 | 0.578 |
| bias return, `M_ENN` (reference + mirror) | 4.032 | 4.473 | 4.751 | 5.464 | 3.562 | 4.120 | 4.681 |
| check: largest gap between a branch's two sense points (nA) | 0.2 | 1.2 | 0.2 | 0.4 | 0.0 | 0.1 | 0.4 |
| sum of the sensed VIN branches | 13.388 | 14.762 | 15.806 | 18.218 | 11.802 | 13.733 | 15.701 |
| `-i(vvin)` (the deck's own probe) | 13.535 | 14.895 | 15.964 | 18.398 | 11.924 | 13.871 | 15.857 |
| remainder: unsensed VIN paths (`M_RCOP` supplying `M_RCOS`, EN clamps, `C_CL`/`C_TS`, `M_CLIM`, `M_TSHUT`, `M_INVP`) | 0.147 | 0.133 | 0.158 | 0.180 | 0.121 | 0.139 | 0.156 |
| Iq, `sim/iq` definition (`-i(vvin)` - 50 mA at full load) | 13.535 | 14.895 | 15.964 | 18.398 | 11.924 | 13.871 | 15.857 |
| `i(ven)`, `i(vvref)` (A, expected 0) | -3.40e-17 / 4.91e-21 | -1.22e-17 / -1.78e-18 | -3.74e-17 / -1.03e-19 | -9.96e-19 / 6.66e-21 | -1.83e-17 / 1.28e-20 | -3.79e-17 / -4.67e-20 | 1.52e-17 / -4.14e-21 |
| `v(vout)` (V) | 1.8079 | 1.8186 | 1.8057 | 1.8027 | 1.8022 | 1.8024 | 1.8027 |
| status | pass | pass | pass | pass | pass | pass | pass |

## Branch currents, `record`, 50 mA

| branch | ff/125C/3.30V | fs/125C/3.63V | ll/125C/3.30V | ll/27C/3.63V | tt/27C/2.97V | tt/27C/3.30V | tt/27C/3.63V |
|---|---|---|---|---|---|---|---|
| reference branch, `R_BIAS` | 1.950 | 2.164 | 2.306 | 2.652 | 1.741 | 2.005 | 2.269 |
| mirror branch, `M_BIASN2` -> `M_BIASP1` | 2.082 | 2.310 | 2.446 | 2.813 | 1.821 | 2.115 | 2.412 |
| error-amplifier tail, `M_TAIL` | 3.099 | 3.477 | 3.738 | 4.382 | 2.772 | 3.274 | 3.789 |
|   `M_IN1` (FB side) | 1.556 | 1.745 | 1.876 | 2.197 | 1.392 | 1.643 | 1.900 |
|   `M_IN2` (VREF side) | 1.543 | 1.732 | 1.862 | 2.184 | 1.380 | 1.631 | 1.888 |
|   `M_IN2S` (soft-start replica) | 0.000 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000 |
| EA output branch, `M_MIRP2` -> `M_MIR2` | 1.570 | 1.762 | 1.892 | 2.216 | 1.400 | 1.655 | 1.917 |
| EA turnaround diode, `M_MIRP1` -> `M_MIR4` | 1.559 | 1.751 | 1.879 | 2.205 | 1.390 | 1.645 | 1.907 |
| current-limit reference, `M_CLP` | 1.312 | 1.024 | 1.056 | 1.021 | 1.029 | 1.023 | 1.021 |
| current-limit sense replica, `M_SENSE` | 14.303 | 13.791 | 12.489 | 12.556 | 13.005 | 12.763 | 12.556 |
| thermal sense, `M_TSPS` | 0.548 | 0.613 | 0.602 | 0.737 | 0.501 | 0.578 | 0.654 |
| thermal reference, `M_TSPR` | 1.492 | 1.675 | 1.727 | 1.952 | 1.215 | 1.441 | 1.675 |
| thermal comparator VIN draw, `M_RCD1` + `M_RCD2` + `M_RCC1` + `M_RCC2` | 0.462 | 0.386 | 0.492 | 0.539 | 0.350 | 0.406 | 0.461 |
|   of which the NB-referenced tail `M_RCTAIL` (`M_RCN1` + `M_RCN2`) | 0.461 | 0.385 | 0.492 | 0.539 | 0.350 | 0.406 | 0.461 |
|   NB-referenced output sink `M_RCOS` (supplied by the unsensed `M_RCOP`) | 0.137 | 0.123 | 0.148 | 0.170 | 0.113 | 0.130 | 0.147 |
| soft-start charge, `M_SSCHG` | 0.001 | 0.000 | 0.001 | 0.000 | 0.000 | 0.000 | 0.000 |
| pass device, `M_PASS` (load + divider) | 50000.600 | 50000.600 | 50000.700 | 50000.700 | 50000.600 | 50000.600 | 50000.600 |
| feedback divider, `R_FB_A/B/C` | 0.576 | 0.576 | 0.678 | 0.678 | 0.576 | 0.576 | 0.576 |
| bias return, `M_ENN` (reference + mirror) | 4.032 | 4.473 | 4.751 | 5.464 | 3.562 | 4.120 | 4.681 |
| check: largest gap between a branch's two sense points (nA) | 23.7 | 23.7 | 22.1 | 22.0 | 23.7 | 23.7 | 23.7 |
| sum of the sensed VIN branches | 50028.978 | 50029.552 | 50029.327 | 50031.771 | 50025.824 | 50027.505 | 50029.261 |
| `-i(vvin)` (the deck's own probe) | 50029.100 | 50029.700 | 50029.500 | 50031.900 | 50025.900 | 50027.600 | 50029.400 |
| remainder: unsensed VIN paths (`M_RCOP` supplying `M_RCOS`, EN clamps, `C_CL`/`C_TS`, `M_CLIM`, `M_TSHUT`, `M_INVP`) | 0.122 | 0.148 | 0.173 | 0.129 | 0.076 | 0.095 | 0.139 |
| Iq, `sim/iq` definition (`-i(vvin)` - 50 mA at full load) | 29.100 | 29.700 | 29.500 | 31.900 | 25.900 | 27.600 | 29.400 |
| `i(ven)`, `i(vvref)` (A, expected 0) | 5.82e-22 / 9.27e-22 | -1.09e-17 / 6.50e-20 | -7.46e-17 / 1.08e-20 | -2.87e-17 / -1.33e-20 | -1.42e-17 / 6.83e-21 | -1.12e-17 / -2.80e-20 | -6.17e-18 / -5.07e-20 |
| `v(vout)` (V) | 1.7986 | 1.7986 | 1.7986 | 1.7990 | 1.7987 | 1.7988 | 1.7989 |
| status | pass | pass | pass | pass | pass | pass | pass |

## Branch currents, `dr013`, no load

| branch | ff/125C/3.30V | fs/125C/3.63V | ll/125C/3.30V | ll/27C/3.63V | tt/27C/2.97V | tt/27C/3.30V | tt/27C/3.63V |
|---|---|---|---|---|---|---|---|
| reference branch, `R_BIAS` | 2.115 | 2.285 | 2.440 | 2.650 | 1.735 | 1.998 | 2.262 |
| mirror branch, `M_BIASN2` -> `M_BIASP1` | 2.255 | 2.437 | 2.586 | 2.810 | 1.815 | 2.108 | 2.404 |
| error-amplifier tail, `M_TAIL` | 3.358 | 3.668 | 3.952 | 4.378 | 2.763 | 3.263 | 3.776 |
|   `M_IN1` (FB side) | 1.626 | 1.707 | 1.935 | 2.164 | 1.366 | 1.614 | 1.866 |
|   `M_IN2` (VREF side) | 1.731 | 1.961 | 2.017 | 2.214 | 1.397 | 1.650 | 1.910 |
|   `M_IN2S` (soft-start replica) | 0.000 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000 |
| EA output branch, `M_MIRP2` -> `M_MIR2` | 1.651 | 1.738 | 1.961 | 2.193 | 1.380 | 1.633 | 1.892 |
| EA turnaround diode, `M_MIRP1` -> `M_MIR4` | 1.749 | 1.982 | 2.036 | 2.235 | 1.406 | 1.664 | 1.929 |
| current-limit reference, `M_CLP` | 0.000 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000 |
| current-limit sense replica, `M_SENSE` | 0.001 | 0.002 | 0.001 | 0.001 | 0.001 | 0.001 | 0.001 |
| thermal sense, `M_TSPS` | 0.586 | 0.641 | 0.631 | 0.736 | 0.500 | 0.577 | 0.653 |
| thermal reference, `M_TSPR` | 1.614 | 1.766 | 1.826 | 1.951 | 1.211 | 1.436 | 1.669 |
| thermal comparator VIN draw, `M_RCD1` + `M_RCD2` + `M_RCC1` + `M_RCC2` | 0.537 | 0.438 | 0.554 | 0.571 | 0.376 | 0.432 | 0.488 |
|   of which the NB-referenced tail `M_RCTAIL` (`M_RCN1` + `M_RCN2`) | 0.536 | 0.437 | 0.554 | 0.571 | 0.376 | 0.432 | 0.488 |
|   NB-referenced output sink `M_RCOS` (supplied by the unsensed `M_RCOP`) | 0.158 | 0.139 | 0.166 | 0.179 | 0.121 | 0.138 | 0.156 |
| soft-start charge, `M_SSCHG` | 0.001 | 0.000 | 0.001 | 0.000 | 0.000 | 0.000 | 0.000 |
| pass device, `M_PASS` (load + divider) | 0.579 | 0.583 | 0.681 | 0.679 | 0.577 | 0.577 | 0.578 |
| feedback divider, `R_FB_A/B/C` | 0.579 | 0.583 | 0.681 | 0.679 | 0.577 | 0.577 | 0.578 |
| bias return, `M_ENN` (reference + mirror) | 4.370 | 4.721 | 5.027 | 5.460 | 3.549 | 4.105 | 4.665 |
| check: largest gap between a branch's two sense points (nA) | 0.2 | 1.2 | 0.2 | 0.4 | 0.0 | 0.1 | 0.4 |
| sum of the sensed VIN branches | 14.447 | 15.538 | 16.669 | 18.205 | 11.765 | 13.689 | 15.651 |
| `-i(vvin)` (the deck's own probe) | 14.606 | 15.678 | 16.835 | 18.384 | 11.886 | 13.827 | 15.806 |
| remainder: unsensed VIN paths (`M_RCOP` supplying `M_RCOS`, EN clamps, `C_CL`/`C_TS`, `M_CLIM`, `M_TSHUT`, `M_INVP`) | 0.158 | 0.140 | 0.166 | 0.180 | 0.121 | 0.138 | 0.156 |
| Iq, `sim/iq` definition (`-i(vvin)` - 50 mA at full load) | 14.606 | 15.678 | 16.835 | 18.384 | 11.886 | 13.827 | 15.806 |
| `i(ven)`, `i(vvref)` (A, expected 0) | -3.45e-17 / -1.21e-19 | -1.08e-17 / -5.58e-19 | -4.16e-17 / 2.02e-19 | -1.46e-17 / -5.48e-19 | -2.11e-17 / 7.56e-20 | -4.12e-17 / -1.40e-19 | -2.58e-17 / -3.45e-19 |
| `v(vout)` (V) | 1.8085 | 1.8198 | 1.8059 | 1.8027 | 1.8022 | 1.8024 | 1.8027 |
| status | pass | pass | pass | pass | pass | pass | pass |

## Branch currents, `dr013`, 50 mA

| branch | ff/125C/3.30V | fs/125C/3.63V | ll/125C/3.30V | ll/27C/3.63V | tt/27C/2.97V | tt/27C/3.30V | tt/27C/3.63V |
|---|---|---|---|---|---|---|---|
| reference branch, `R_BIAS` | 2.115 | 2.285 | 2.440 | 2.650 | 1.735 | 1.998 | 2.262 |
| mirror branch, `M_BIASN2` -> `M_BIASP1` | 2.255 | 2.437 | 2.586 | 2.810 | 1.815 | 2.108 | 2.404 |
| error-amplifier tail, `M_TAIL` | 3.358 | 3.669 | 3.953 | 4.378 | 2.763 | 3.264 | 3.776 |
|   `M_IN1` (FB side) | 1.686 | 1.841 | 1.984 | 2.195 | 1.388 | 1.638 | 1.894 |
|   `M_IN2` (VREF side) | 1.673 | 1.828 | 1.969 | 2.183 | 1.376 | 1.626 | 1.882 |
|   `M_IN2S` (soft-start replica) | 0.000 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000 |
| EA output branch, `M_MIRP2` -> `M_MIR2` | 1.701 | 1.858 | 2.000 | 2.214 | 1.395 | 1.650 | 1.911 |
| EA turnaround diode, `M_MIRP1` -> `M_MIR4` | 1.690 | 1.847 | 1.987 | 2.203 | 1.385 | 1.640 | 1.901 |
| current-limit reference, `M_CLP` | 1.312 | 1.025 | 1.056 | 1.021 | 1.029 | 1.023 | 1.021 |
| current-limit sense replica, `M_SENSE` | 14.303 | 13.791 | 12.489 | 12.556 | 13.005 | 12.763 | 12.556 |
| thermal sense, `M_TSPS` | 0.586 | 0.641 | 0.631 | 0.736 | 0.500 | 0.577 | 0.652 |
| thermal reference, `M_TSPR` | 1.614 | 1.765 | 1.825 | 1.950 | 1.211 | 1.436 | 1.669 |
| thermal comparator VIN draw, `M_RCD1` + `M_RCD2` + `M_RCC1` + `M_RCC2` | 0.500 | 0.408 | 0.520 | 0.539 | 0.349 | 0.404 | 0.460 |
|   of which the NB-referenced tail `M_RCTAIL` (`M_RCN1` + `M_RCN2`) | 0.499 | 0.407 | 0.520 | 0.539 | 0.349 | 0.404 | 0.460 |
|   NB-referenced output sink `M_RCOS` (supplied by the unsensed `M_RCOP`) | 0.147 | 0.130 | 0.156 | 0.170 | 0.113 | 0.130 | 0.147 |
| soft-start charge, `M_SSCHG` | 0.001 | 0.000 | 0.001 | 0.000 | 0.000 | 0.000 | 0.000 |
| pass device, `M_PASS` (load + divider) | 50000.600 | 50000.600 | 50000.700 | 50000.700 | 50000.600 | 50000.600 | 50000.600 |
| feedback divider, `R_FB_A/B/C` | 0.576 | 0.576 | 0.678 | 0.678 | 0.576 | 0.576 | 0.576 |
| bias return, `M_ENN` (reference + mirror) | 4.370 | 4.721 | 5.027 | 5.460 | 3.549 | 4.105 | 4.665 |
| check: largest gap between a branch's two sense points (nA) | 23.7 | 23.7 | 22.1 | 22.0 | 23.7 | 23.7 | 23.7 |
| sum of the sensed VIN branches | 50030.035 | 50030.326 | 50030.188 | 50031.758 | 50025.787 | 50027.461 | 50029.211 |
| `-i(vvin)` (the deck's own probe) | 50030.200 | 50030.400 | 50030.300 | 50031.900 | 50025.900 | 50027.600 | 50029.300 |
| remainder: unsensed VIN paths (`M_RCOP` supplying `M_RCOS`, EN clamps, `C_CL`/`C_TS`, `M_CLIM`, `M_TSHUT`, `M_INVP`) | 0.165 | 0.074 | 0.112 | 0.142 | 0.113 | 0.139 | 0.089 |
| Iq, `sim/iq` definition (`-i(vvin)` - 50 mA at full load) | 30.200 | 30.400 | 30.300 | 31.900 | 25.900 | 27.600 | 29.300 |
| `i(ven)`, `i(vvref)` (A, expected 0) | -6.66e-17 / -5.87e-20 | -1.12e-17 / -1.66e-19 | -7.56e-17 / 1.32e-19 | 2.37e-17 / 2.57e-21 | -1.68e-17 / 1.91e-20 | -2.60e-17 / 7.10e-20 | -2.31e-17 / -9.50e-20 |
| `v(vout)` (V) | 1.7986 | 1.7986 | 1.7986 | 1.7990 | 1.7987 | 1.7988 | 1.7989 |
| status | pass | pass | pass | pass | pass | pass | pass |

## Branch currents, `k2h`, no load

| branch | ff/125C/3.30V | fs/125C/3.63V | ll/125C/3.30V | ll/27C/3.63V | tt/27C/2.97V | tt/27C/3.30V | tt/27C/3.63V |
|---|---|---|---|---|---|---|---|
| reference branch, `R_BIAS` | 0.968 | 1.045 | 1.119 | 1.207 | 0.793 | 0.911 | 1.029 |
| mirror branch, `M_BIASN2` -> `M_BIASP1` | 2.087 | 2.252 | 2.394 | 2.586 | 1.672 | 1.940 | 2.211 |
| error-amplifier tail, `M_TAIL` | 3.105 | 3.388 | 3.659 | 4.046 | 2.555 | 3.016 | 3.489 |
|   `M_IN1` (FB side) | 1.506 | 1.584 | 1.792 | 2.000 | 1.263 | 1.491 | 1.724 |
|   `M_IN2` (VREF side) | 1.599 | 1.804 | 1.867 | 2.046 | 1.291 | 1.525 | 1.765 |
|   `M_IN2S` (soft-start replica) | 0.000 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000 |
| EA output branch, `M_MIRP2` -> `M_MIR2` | 1.529 | 1.613 | 1.816 | 2.027 | 1.277 | 1.509 | 1.749 |
| EA turnaround diode, `M_MIRP1` -> `M_MIR4` | 1.616 | 1.823 | 1.884 | 2.066 | 1.301 | 1.538 | 1.783 |
| current-limit reference, `M_CLP` | 0.000 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000 |
| current-limit sense replica, `M_SENSE` | 0.001 | 0.002 | 0.001 | 0.001 | 0.001 | 0.001 | 0.001 |
| thermal sense, `M_TSPS` | 0.550 | 0.601 | 0.592 | 0.691 | 0.469 | 0.540 | 0.612 |
| thermal reference, `M_TSPR` | 1.496 | 1.634 | 1.691 | 1.795 | 1.116 | 1.322 | 1.536 |
| thermal comparator VIN draw, `M_RCD1` + `M_RCD2` + `M_RCC1` + `M_RCC2` | 0.252 | 0.199 | 0.258 | 0.261 | 0.174 | 0.199 | 0.224 |
|   of which the NB-referenced tail `M_RCTAIL` (`M_RCN1` + `M_RCN2`) | 0.252 | 0.199 | 0.258 | 0.261 | 0.174 | 0.199 | 0.224 |
|   NB-referenced output sink `M_RCOS` (supplied by the unsensed `M_RCOP`) | 0.076 | 0.066 | 0.080 | 0.086 | 0.058 | 0.067 | 0.075 |
| soft-start charge, `M_SSCHG` | 0.001 | 0.000 | 0.001 | 0.000 | 0.000 | 0.000 | 0.000 |
| pass device, `M_PASS` (load + divider) | 0.579 | 0.582 | 0.681 | 0.679 | 0.577 | 0.577 | 0.578 |
| feedback divider, `R_FB_A/B/C` | 0.579 | 0.582 | 0.681 | 0.679 | 0.577 | 0.577 | 0.578 |
| bias return, `M_ENN` (reference + mirror) | 3.055 | 3.295 | 3.512 | 3.792 | 2.464 | 2.850 | 3.240 |
| check: largest gap between a branch's two sense points (nA) | 0.3 | 1.3 | 0.2 | 0.4 | 0.0 | 0.1 | 0.4 |
| sum of the sensed VIN branches | 12.185 | 13.140 | 14.094 | 15.359 | 9.934 | 11.553 | 13.210 |
| `-i(vvin)` (the deck's own probe) | 12.262 | 13.206 | 14.175 | 15.445 | 9.992 | 11.620 | 13.285 |
| remainder: unsensed VIN paths (`M_RCOP` supplying `M_RCOS`, EN clamps, `C_CL`/`C_TS`, `M_CLIM`, `M_TSHUT`, `M_INVP`) | 0.076 | 0.066 | 0.080 | 0.086 | 0.058 | 0.067 | 0.075 |
| Iq, `sim/iq` definition (`-i(vvin)` - 50 mA at full load) | 12.262 | 13.206 | 14.175 | 15.445 | 9.992 | 11.620 | 13.285 |
| `i(ven)`, `i(vvref)` (A, expected 0) | -3.33e-17 / -3.93e-20 | -1.31e-17 / -2.16e-18 | -4.13e-17 / -5.06e-20 | -8.63e-19 / 6.94e-21 | -3.55e-17 / -1.28e-20 | -3.91e-17 / 2.73e-20 | -9.71e-19 / -9.10e-22 |
| `v(vout)` (V) | 1.8079 | 1.8180 | 1.8056 | 1.8027 | 1.8022 | 1.8023 | 1.8026 |
| status | pass | pass | pass | pass | pass | pass | pass |

## Branch currents, `k2h`, 50 mA

| branch | ff/125C/3.30V | fs/125C/3.63V | ll/125C/3.30V | ll/27C/3.63V | tt/27C/2.97V | tt/27C/3.30V | tt/27C/3.63V |
|---|---|---|---|---|---|---|---|
| reference branch, `R_BIAS` | 0.968 | 1.045 | 1.119 | 1.207 | 0.793 | 0.911 | 1.029 |
| mirror branch, `M_BIASN2` -> `M_BIASP1` | 2.087 | 2.252 | 2.394 | 2.586 | 1.672 | 1.940 | 2.211 |
| error-amplifier tail, `M_TAIL` | 3.106 | 3.389 | 3.659 | 4.046 | 2.555 | 3.016 | 3.489 |
|   `M_IN1` (FB side) | 1.559 | 1.701 | 1.837 | 2.029 | 1.283 | 1.514 | 1.750 |
|   `M_IN2` (VREF side) | 1.547 | 1.688 | 1.822 | 2.017 | 1.272 | 1.502 | 1.739 |
|   `M_IN2S` (soft-start replica) | 0.000 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000 |
| EA output branch, `M_MIRP2` -> `M_MIR2` | 1.573 | 1.717 | 1.852 | 2.047 | 1.291 | 1.525 | 1.766 |
| EA turnaround diode, `M_MIRP1` -> `M_MIR4` | 1.563 | 1.707 | 1.840 | 2.036 | 1.281 | 1.515 | 1.756 |
| current-limit reference, `M_CLP` | 1.312 | 1.024 | 1.056 | 1.021 | 1.029 | 1.023 | 1.021 |
| current-limit sense replica, `M_SENSE` | 14.303 | 13.791 | 12.489 | 12.556 | 13.005 | 12.763 | 12.557 |
| thermal sense, `M_TSPS` | 0.549 | 0.601 | 0.592 | 0.690 | 0.469 | 0.540 | 0.611 |
| thermal reference, `M_TSPR` | 1.495 | 1.633 | 1.691 | 1.795 | 1.115 | 1.322 | 1.535 |
| thermal comparator VIN draw, `M_RCD1` + `M_RCD2` + `M_RCC1` + `M_RCC2` | 0.233 | 0.184 | 0.240 | 0.244 | 0.160 | 0.185 | 0.209 |
|   of which the NB-referenced tail `M_RCTAIL` (`M_RCN1` + `M_RCN2`) | 0.232 | 0.184 | 0.240 | 0.244 | 0.160 | 0.185 | 0.209 |
|   NB-referenced output sink `M_RCOS` (supplied by the unsensed `M_RCOP`) | 0.070 | 0.061 | 0.074 | 0.081 | 0.054 | 0.062 | 0.070 |
| soft-start charge, `M_SSCHG` | 0.001 | 0.000 | 0.001 | 0.000 | 0.000 | 0.000 | 0.000 |
| pass device, `M_PASS` (load + divider) | 50000.600 | 50000.600 | 50000.700 | 50000.700 | 50000.600 | 50000.600 | 50000.600 |
| feedback divider, `R_FB_A/B/C` | 0.576 | 0.576 | 0.678 | 0.678 | 0.576 | 0.576 | 0.576 |
| bias return, `M_ENN` (reference + mirror) | 3.055 | 3.295 | 3.512 | 3.792 | 2.464 | 2.850 | 3.240 |
| check: largest gap between a branch's two sense points (nA) | 23.7 | 23.7 | 22.1 | 22.0 | 23.7 | 23.7 | 23.7 |
| sum of the sensed VIN branches | 50027.791 | 50027.944 | 50027.631 | 50028.928 | 50023.970 | 50025.339 | 50026.785 |
| `-i(vvin)` (the deck's own probe) | 50027.800 | 50028.000 | 50027.700 | 50029.000 | 50024.000 | 50025.400 | 50026.800 |
| remainder: unsensed VIN paths (`M_RCOP` supplying `M_RCOS`, EN clamps, `C_CL`/`C_TS`, `M_CLIM`, `M_TSHUT`, `M_INVP`) | 0.009 | 0.056 | 0.069 | 0.072 | 0.030 | 0.061 | 0.015 |
| Iq, `sim/iq` definition (`-i(vvin)` - 50 mA at full load) | 27.800 | 28.000 | 27.700 | 29.000 | 24.000 | 25.400 | 26.800 |
| `i(ven)`, `i(vvref)` (A, expected 0) | -5.97e-17 / 6.26e-20 | -1.39e-17 / 3.26e-21 | -8.81e-17 / -4.69e-20 | -1.88e-19 / -4.11e-20 | -2.88e-17 / -4.36e-20 | -3.89e-17 / -5.83e-21 | -2.01e-17 / -8.06e-20 |
| `v(vout)` (V) | 1.7986 | 1.7986 | 1.7986 | 1.7989 | 1.7987 | 1.7988 | 1.7989 |
| status | pass | pass | pass | pass | pass | pass | pass |

## Load-dependent share (50 mA minus no load)

| branch | ff/125C/3.30V | fs/125C/3.63V | ll/125C/3.30V | ll/27C/3.63V | tt/27C/2.97V | tt/27C/3.30V | tt/27C/3.63V |
|---|---|---|---|---|---|---|---|
| `record` reference branch, `R_BIAS` | +0.000 | +0.000 | +0.000 | +0.000 | +0.000 | +0.000 | +0.000 |
| `record` mirror branch, `M_BIASN2` -> `M_BIASP1` | +0.000 | +0.000 | +0.000 | +0.000 | +0.000 | +0.000 | +0.000 |
| `record` error-amplifier tail, `M_TAIL` | +0.001 | +0.001 | +0.000 | +0.000 | +0.000 | +0.000 | +0.000 |
| `record`   `M_IN1` (FB side) | +0.053 | +0.122 | +0.046 | +0.031 | +0.021 | +0.024 | +0.028 |
| `record`   `M_IN2` (VREF side) | -0.052 | -0.121 | -0.045 | -0.031 | -0.021 | -0.024 | -0.028 |
| `record`   `M_IN2S` (soft-start replica) | -0.000 | +0.000 | -0.000 | -0.000 | -0.000 | -0.000 | -0.000 |
| `record` EA output branch, `M_MIRP2` -> `M_MIR2` | +0.044 | +0.109 | +0.036 | +0.021 | +0.015 | +0.017 | +0.019 |
| `record` EA turnaround diode, `M_MIRP1` -> `M_MIR4` | -0.053 | -0.122 | -0.046 | -0.031 | -0.021 | -0.024 | -0.028 |
| `record` current-limit reference, `M_CLP` | +1.311 | +1.024 | +1.056 | +1.021 | +1.029 | +1.023 | +1.021 |
| `record` current-limit sense replica, `M_SENSE` | +14.302 | +13.790 | +12.488 | +12.555 | +13.004 | +12.762 | +12.555 |
| `record` thermal sense, `M_TSPS` | -0.000 | -0.000 | -0.000 | -0.000 | -0.000 | -0.000 | -0.000 |
| `record` thermal reference, `M_TSPR` | -0.001 | -0.001 | -0.001 | -0.000 | -0.000 | -0.000 | -0.000 |
| `record` thermal comparator VIN draw, `M_RCD1` + `M_RCD2` + `M_RCC1` + `M_RCC2` | -0.035 | -0.029 | -0.033 | -0.032 | -0.027 | -0.028 | -0.029 |
| `record`   of which the NB-referenced tail `M_RCTAIL` (`M_RCN1` + `M_RCN2`) | -0.035 | -0.029 | -0.033 | -0.032 | -0.027 | -0.028 | -0.029 |
| `record`   NB-referenced output sink `M_RCOS` (supplied by the unsensed `M_RCOP`) | -0.010 | -0.009 | -0.010 | -0.010 | -0.008 | -0.008 | -0.009 |
| `record` soft-start charge, `M_SSCHG` | -0.000 | -0.000 | -0.000 | -0.000 | +0.000 | -0.000 | -0.000 |
| `record` feedback divider, `R_FB_A/B/C` | -0.003 | -0.006 | -0.003 | -0.001 | -0.001 | -0.001 | -0.001 |
| `record` bias return, `M_ENN` (reference + mirror) | +0.000 | +0.000 | +0.000 | +0.000 | +0.000 | +0.000 | +0.000 |
| `record` **Iq** | +15.565 | +14.805 | +13.536 | +13.502 | +13.977 | +13.729 | +13.543 |
| `dr013` reference branch, `R_BIAS` | +0.000 | +0.000 | +0.000 | +0.000 | +0.000 | +0.000 | +0.000 |
| `dr013` mirror branch, `M_BIASN2` -> `M_BIASP1` | +0.000 | +0.000 | +0.000 | +0.000 | +0.000 | +0.000 | +0.000 |
| `dr013` error-amplifier tail, `M_TAIL` | +0.001 | +0.001 | +0.001 | +0.000 | +0.000 | +0.000 | +0.000 |
| `dr013`   `M_IN1` (FB side) | +0.059 | +0.135 | +0.049 | +0.031 | +0.021 | +0.024 | +0.028 |
| `dr013`   `M_IN2` (VREF side) | -0.059 | -0.133 | -0.048 | -0.031 | -0.021 | -0.024 | -0.028 |
| `dr013`   `M_IN2S` (soft-start replica) | -0.000 | +0.000 | -0.000 | -0.000 | -0.000 | -0.000 | -0.000 |
| `dr013` EA output branch, `M_MIRP2` -> `M_MIR2` | +0.050 | +0.121 | +0.039 | +0.021 | +0.015 | +0.017 | +0.019 |
| `dr013` EA turnaround diode, `M_MIRP1` -> `M_MIR4` | -0.059 | -0.134 | -0.048 | -0.031 | -0.021 | -0.024 | -0.028 |
| `dr013` current-limit reference, `M_CLP` | +1.312 | +1.024 | +1.056 | +1.021 | +1.029 | +1.023 | +1.021 |
| `dr013` current-limit sense replica, `M_SENSE` | +14.302 | +13.789 | +12.488 | +12.555 | +13.004 | +12.762 | +12.555 |
| `dr013` thermal sense, `M_TSPS` | -0.000 | -0.000 | -0.000 | -0.000 | -0.000 | -0.000 | -0.000 |
| `dr013` thermal reference, `M_TSPR` | -0.001 | -0.001 | -0.001 | -0.000 | -0.000 | -0.000 | -0.000 |
| `dr013` thermal comparator VIN draw, `M_RCD1` + `M_RCD2` + `M_RCC1` + `M_RCC2` | -0.037 | -0.030 | -0.034 | -0.032 | -0.027 | -0.028 | -0.029 |
| `dr013`   of which the NB-referenced tail `M_RCTAIL` (`M_RCN1` + `M_RCN2`) | -0.037 | -0.030 | -0.034 | -0.032 | -0.027 | -0.028 | -0.029 |
| `dr013`   NB-referenced output sink `M_RCOS` (supplied by the unsensed `M_RCOP`) | -0.011 | -0.009 | -0.010 | -0.010 | -0.008 | -0.008 | -0.009 |
| `dr013` soft-start charge, `M_SSCHG` | +0.000 | -0.000 | -0.000 | -0.000 | +0.000 | -0.000 | -0.000 |
| `dr013` feedback divider, `R_FB_A/B/C` | -0.003 | -0.007 | -0.003 | -0.001 | -0.001 | -0.001 | -0.001 |
| `dr013` bias return, `M_ENN` (reference + mirror) | +0.000 | +0.000 | +0.000 | +0.000 | +0.000 | +0.000 | +0.000 |
| `dr013` **Iq** | +15.594 | +14.722 | +13.465 | +13.516 | +14.014 | +13.773 | +13.493 |
| `k2h` reference branch, `R_BIAS` | +0.000 | +0.000 | +0.000 | +0.000 | +0.000 | +0.000 | +0.000 |
| `k2h` mirror branch, `M_BIASN2` -> `M_BIASP1` | +0.000 | +0.000 | +0.000 | +0.000 | +0.000 | +0.000 | +0.000 |
| `k2h` error-amplifier tail, `M_TAIL` | +0.001 | +0.001 | +0.000 | +0.000 | +0.000 | +0.000 | +0.000 |
| `k2h`   `M_IN1` (FB side) | +0.053 | +0.117 | +0.045 | +0.029 | +0.020 | +0.023 | +0.026 |
| `k2h`   `M_IN2` (VREF side) | -0.053 | -0.116 | -0.044 | -0.029 | -0.020 | -0.022 | -0.026 |
| `k2h`   `M_IN2S` (soft-start replica) | -0.000 | +0.000 | -0.000 | -0.000 | -0.000 | -0.000 | -0.000 |
| `k2h` EA output branch, `M_MIRP2` -> `M_MIR2` | +0.045 | +0.104 | +0.036 | +0.019 | +0.014 | +0.016 | +0.017 |
| `k2h` EA turnaround diode, `M_MIRP1` -> `M_MIR4` | -0.053 | -0.117 | -0.045 | -0.029 | -0.020 | -0.023 | -0.026 |
| `k2h` current-limit reference, `M_CLP` | +1.311 | +1.024 | +1.056 | +1.021 | +1.029 | +1.023 | +1.021 |
| `k2h` current-limit sense replica, `M_SENSE` | +14.302 | +13.790 | +12.488 | +12.555 | +13.004 | +12.762 | +12.556 |
| `k2h` thermal sense, `M_TSPS` | -0.000 | -0.000 | -0.000 | -0.000 | -0.000 | -0.000 | -0.000 |
| `k2h` thermal reference, `M_TSPR` | -0.001 | -0.001 | -0.001 | -0.000 | -0.000 | -0.000 | -0.000 |
| `k2h` thermal comparator VIN draw, `M_RCD1` + `M_RCD2` + `M_RCC1` + `M_RCC2` | -0.020 | -0.015 | -0.018 | -0.017 | -0.014 | -0.014 | -0.015 |
| `k2h`   of which the NB-referenced tail `M_RCTAIL` (`M_RCN1` + `M_RCN2`) | -0.020 | -0.015 | -0.018 | -0.017 | -0.014 | -0.014 | -0.015 |
| `k2h`   NB-referenced output sink `M_RCOS` (supplied by the unsensed `M_RCOP`) | -0.006 | -0.005 | -0.005 | -0.005 | -0.005 | -0.005 | -0.005 |
| `k2h` soft-start charge, `M_SSCHG` | -0.000 | +0.000 | +0.000 | +0.000 | +0.000 | +0.000 | -0.000 |
| `k2h` feedback divider, `R_FB_A/B/C` | -0.003 | -0.006 | -0.003 | -0.001 | -0.001 | -0.001 | -0.001 |
| `k2h` bias return, `M_ENN` (reference + mirror) | +0.000 | +0.000 | +0.000 | +0.000 | +0.000 | +0.000 | +0.000 |
| `k2h` **Iq** | +15.538 | +14.794 | +13.526 | +13.555 | +14.008 | +13.780 | +13.515 |

## What moves with VIN (tt/27C)

| branch | tt/27C/2.97V | tt/27C/3.30V | tt/27C/3.63V minus 2.97V |
|---|---|---|---|
| `record` noload reference branch, `R_BIAS` | 1.741 | 2.005 | +0.529 |
| `record` noload mirror branch, `M_BIASN2` -> `M_BIASP1` | 1.821 | 2.115 | +0.591 |
| `record` noload error-amplifier tail, `M_TAIL` | 2.772 | 3.274 | +1.016 |
| `record` noload   `M_IN1` (FB side) | 1.371 | 1.619 | +0.501 |
| `record` noload   `M_IN2` (VREF side) | 1.401 | 1.655 | +0.515 |
| `record` noload   `M_IN2S` (soft-start replica) | 0.000 | 0.000 | +0.000 |
| `record` noload EA output branch, `M_MIRP2` -> `M_MIR2` | 1.385 | 1.638 | +0.513 |
| `record` noload EA turnaround diode, `M_MIRP1` -> `M_MIR4` | 1.411 | 1.669 | +0.524 |
| `record` noload current-limit reference, `M_CLP` | 0.000 | 0.000 | -0.000 |
| `record` noload current-limit sense replica, `M_SENSE` | 0.001 | 0.001 | -0.000 |
| `record` noload thermal sense, `M_TSPS` | 0.502 | 0.578 | +0.153 |
| `record` noload thermal reference, `M_TSPR` | 1.215 | 1.441 | +0.460 |
| `record` noload thermal comparator VIN draw, `M_RCD1` + `M_RCD2` + `M_RCC1` + `M_RCC2` | 0.377 | 0.434 | +0.113 |
| `record` noload   of which the NB-referenced tail `M_RCTAIL` (`M_RCN1` + `M_RCN2`) | 0.377 | 0.434 | +0.113 |
| `record` noload   NB-referenced output sink `M_RCOS` (supplied by the unsensed `M_RCOP`) | 0.121 | 0.139 | +0.035 |
| `record` noload soft-start charge, `M_SSCHG` | 0.000 | 0.000 | +0.000 |
| `record` noload pass device, `M_PASS` (load + divider) | 0.577 | 0.577 | +0.000 |
| `record` noload feedback divider, `R_FB_A/B/C` | 0.577 | 0.577 | +0.000 |
| `record` noload bias return, `M_ENN` (reference + mirror) | 3.562 | 4.120 | +1.120 |
| `record` noload **Iq** | 11.924 | 13.871 | +3.934 |
| `record` 50ma reference branch, `R_BIAS` | 1.741 | 2.005 | +0.529 |
| `record` 50ma mirror branch, `M_BIASN2` -> `M_BIASP1` | 1.821 | 2.115 | +0.591 |
| `record` 50ma error-amplifier tail, `M_TAIL` | 2.772 | 3.274 | +1.016 |
| `record` 50ma   `M_IN1` (FB side) | 1.392 | 1.643 | +0.508 |
| `record` 50ma   `M_IN2` (VREF side) | 1.380 | 1.631 | +0.508 |
| `record` 50ma   `M_IN2S` (soft-start replica) | 0.000 | 0.000 | +0.000 |
| `record` 50ma EA output branch, `M_MIRP2` -> `M_MIR2` | 1.400 | 1.655 | +0.517 |
| `record` 50ma EA turnaround diode, `M_MIRP1` -> `M_MIR4` | 1.390 | 1.645 | +0.517 |
| `record` 50ma current-limit reference, `M_CLP` | 1.029 | 1.023 | -0.008 |
| `record` 50ma current-limit sense replica, `M_SENSE` | 13.005 | 12.763 | -0.449 |
| `record` 50ma thermal sense, `M_TSPS` | 0.501 | 0.578 | +0.153 |
| `record` 50ma thermal reference, `M_TSPR` | 1.215 | 1.441 | +0.460 |
| `record` 50ma thermal comparator VIN draw, `M_RCD1` + `M_RCD2` + `M_RCC1` + `M_RCC2` | 0.350 | 0.406 | +0.111 |
| `record` 50ma   of which the NB-referenced tail `M_RCTAIL` (`M_RCN1` + `M_RCN2`) | 0.350 | 0.406 | +0.111 |
| `record` 50ma   NB-referenced output sink `M_RCOS` (supplied by the unsensed `M_RCOP`) | 0.113 | 0.130 | +0.034 |
| `record` 50ma soft-start charge, `M_SSCHG` | 0.000 | 0.000 | +0.000 |
| `record` 50ma pass device, `M_PASS` (load + divider) | 50000.600 | 50000.600 | +0.000 |
| `record` 50ma feedback divider, `R_FB_A/B/C` | 0.576 | 0.576 | +0.000 |
| `record` 50ma bias return, `M_ENN` (reference + mirror) | 3.562 | 4.120 | +1.120 |
| `record` 50ma **Iq** | 25.900 | 27.600 | +3.500 |
| `dr013` noload reference branch, `R_BIAS` | 1.735 | 1.998 | +0.527 |
| `dr013` noload mirror branch, `M_BIASN2` -> `M_BIASP1` | 1.815 | 2.108 | +0.589 |
| `dr013` noload error-amplifier tail, `M_TAIL` | 2.763 | 3.263 | +1.013 |
| `dr013` noload   `M_IN1` (FB side) | 1.366 | 1.614 | +0.500 |
| `dr013` noload   `M_IN2` (VREF side) | 1.397 | 1.650 | +0.514 |
| `dr013` noload   `M_IN2S` (soft-start replica) | 0.000 | 0.000 | +0.000 |
| `dr013` noload EA output branch, `M_MIRP2` -> `M_MIR2` | 1.380 | 1.633 | +0.512 |
| `dr013` noload EA turnaround diode, `M_MIRP1` -> `M_MIR4` | 1.406 | 1.664 | +0.522 |
| `dr013` noload current-limit reference, `M_CLP` | 0.000 | 0.000 | -0.000 |
| `dr013` noload current-limit sense replica, `M_SENSE` | 0.001 | 0.001 | -0.000 |
| `dr013` noload thermal sense, `M_TSPS` | 0.500 | 0.577 | +0.152 |
| `dr013` noload thermal reference, `M_TSPR` | 1.211 | 1.436 | +0.458 |
| `dr013` noload thermal comparator VIN draw, `M_RCD1` + `M_RCD2` + `M_RCC1` + `M_RCC2` | 0.376 | 0.432 | +0.112 |
| `dr013` noload   of which the NB-referenced tail `M_RCTAIL` (`M_RCN1` + `M_RCN2`) | 0.376 | 0.432 | +0.112 |
| `dr013` noload   NB-referenced output sink `M_RCOS` (supplied by the unsensed `M_RCOP`) | 0.121 | 0.138 | +0.035 |
| `dr013` noload soft-start charge, `M_SSCHG` | 0.000 | 0.000 | +0.000 |
| `dr013` noload pass device, `M_PASS` (load + divider) | 0.577 | 0.577 | +0.000 |
| `dr013` noload feedback divider, `R_FB_A/B/C` | 0.577 | 0.577 | +0.000 |
| `dr013` noload bias return, `M_ENN` (reference + mirror) | 3.549 | 4.105 | +1.116 |
| `dr013` noload **Iq** | 11.886 | 13.827 | +3.921 |
| `dr013` 50ma reference branch, `R_BIAS` | 1.735 | 1.998 | +0.527 |
| `dr013` 50ma mirror branch, `M_BIASN2` -> `M_BIASP1` | 1.815 | 2.108 | +0.589 |
| `dr013` 50ma error-amplifier tail, `M_TAIL` | 2.763 | 3.264 | +1.013 |
| `dr013` 50ma   `M_IN1` (FB side) | 1.388 | 1.638 | +0.507 |
| `dr013` 50ma   `M_IN2` (VREF side) | 1.376 | 1.626 | +0.507 |
| `dr013` 50ma   `M_IN2S` (soft-start replica) | 0.000 | 0.000 | +0.000 |
| `dr013` 50ma EA output branch, `M_MIRP2` -> `M_MIR2` | 1.395 | 1.650 | +0.515 |
| `dr013` 50ma EA turnaround diode, `M_MIRP1` -> `M_MIR4` | 1.385 | 1.640 | +0.515 |
| `dr013` 50ma current-limit reference, `M_CLP` | 1.029 | 1.023 | -0.008 |
| `dr013` 50ma current-limit sense replica, `M_SENSE` | 13.005 | 12.763 | -0.449 |
| `dr013` 50ma thermal sense, `M_TSPS` | 0.500 | 0.577 | +0.152 |
| `dr013` 50ma thermal reference, `M_TSPR` | 1.211 | 1.436 | +0.458 |
| `dr013` 50ma thermal comparator VIN draw, `M_RCD1` + `M_RCD2` + `M_RCC1` + `M_RCC2` | 0.349 | 0.404 | +0.111 |
| `dr013` 50ma   of which the NB-referenced tail `M_RCTAIL` (`M_RCN1` + `M_RCN2`) | 0.349 | 0.404 | +0.111 |
| `dr013` 50ma   NB-referenced output sink `M_RCOS` (supplied by the unsensed `M_RCOP`) | 0.113 | 0.130 | +0.034 |
| `dr013` 50ma soft-start charge, `M_SSCHG` | 0.000 | 0.000 | +0.000 |
| `dr013` 50ma pass device, `M_PASS` (load + divider) | 50000.600 | 50000.600 | +0.000 |
| `dr013` 50ma feedback divider, `R_FB_A/B/C` | 0.576 | 0.576 | +0.000 |
| `dr013` 50ma bias return, `M_ENN` (reference + mirror) | 3.549 | 4.105 | +1.116 |
| `dr013` 50ma **Iq** | 25.900 | 27.600 | +3.400 |
| `k2h` noload reference branch, `R_BIAS` | 0.793 | 0.911 | +0.236 |
| `k2h` noload mirror branch, `M_BIASN2` -> `M_BIASP1` | 1.672 | 1.940 | +0.539 |
| `k2h` noload error-amplifier tail, `M_TAIL` | 2.555 | 3.016 | +0.934 |
| `k2h` noload   `M_IN1` (FB side) | 1.263 | 1.491 | +0.461 |
| `k2h` noload   `M_IN2` (VREF side) | 1.291 | 1.525 | +0.474 |
| `k2h` noload   `M_IN2S` (soft-start replica) | 0.000 | 0.000 | +0.000 |
| `k2h` noload EA output branch, `M_MIRP2` -> `M_MIR2` | 1.277 | 1.509 | +0.472 |
| `k2h` noload EA turnaround diode, `M_MIRP1` -> `M_MIR4` | 1.301 | 1.538 | +0.482 |
| `k2h` noload current-limit reference, `M_CLP` | 0.000 | 0.000 | -0.000 |
| `k2h` noload current-limit sense replica, `M_SENSE` | 0.001 | 0.001 | -0.000 |
| `k2h` noload thermal sense, `M_TSPS` | 0.469 | 0.540 | +0.143 |
| `k2h` noload thermal reference, `M_TSPR` | 1.116 | 1.322 | +0.420 |
| `k2h` noload thermal comparator VIN draw, `M_RCD1` + `M_RCD2` + `M_RCC1` + `M_RCC2` | 0.174 | 0.199 | +0.050 |
| `k2h` noload   of which the NB-referenced tail `M_RCTAIL` (`M_RCN1` + `M_RCN2`) | 0.174 | 0.199 | +0.050 |
| `k2h` noload   NB-referenced output sink `M_RCOS` (supplied by the unsensed `M_RCOP`) | 0.058 | 0.067 | +0.017 |
| `k2h` noload soft-start charge, `M_SSCHG` | 0.000 | 0.000 | +0.000 |
| `k2h` noload pass device, `M_PASS` (load + divider) | 0.577 | 0.577 | +0.000 |
| `k2h` noload feedback divider, `R_FB_A/B/C` | 0.577 | 0.577 | +0.000 |
| `k2h` noload bias return, `M_ENN` (reference + mirror) | 2.464 | 2.850 | +0.775 |
| `k2h` noload **Iq** | 9.992 | 11.620 | +3.293 |
| `k2h` 50ma reference branch, `R_BIAS` | 0.793 | 0.911 | +0.236 |
| `k2h` 50ma mirror branch, `M_BIASN2` -> `M_BIASP1` | 1.672 | 1.940 | +0.539 |
| `k2h` 50ma error-amplifier tail, `M_TAIL` | 2.555 | 3.016 | +0.934 |
| `k2h` 50ma   `M_IN1` (FB side) | 1.283 | 1.514 | +0.467 |
| `k2h` 50ma   `M_IN2` (VREF side) | 1.272 | 1.502 | +0.467 |
| `k2h` 50ma   `M_IN2S` (soft-start replica) | 0.000 | 0.000 | +0.000 |
| `k2h` 50ma EA output branch, `M_MIRP2` -> `M_MIR2` | 1.291 | 1.525 | +0.475 |
| `k2h` 50ma EA turnaround diode, `M_MIRP1` -> `M_MIR4` | 1.281 | 1.515 | +0.475 |
| `k2h` 50ma current-limit reference, `M_CLP` | 1.029 | 1.023 | -0.008 |
| `k2h` 50ma current-limit sense replica, `M_SENSE` | 13.005 | 12.763 | -0.449 |
| `k2h` 50ma thermal sense, `M_TSPS` | 0.469 | 0.540 | +0.143 |
| `k2h` 50ma thermal reference, `M_TSPR` | 1.115 | 1.322 | +0.420 |
| `k2h` 50ma thermal comparator VIN draw, `M_RCD1` + `M_RCD2` + `M_RCC1` + `M_RCC2` | 0.160 | 0.185 | +0.049 |
| `k2h` 50ma   of which the NB-referenced tail `M_RCTAIL` (`M_RCN1` + `M_RCN2`) | 0.160 | 0.185 | +0.049 |
| `k2h` 50ma   NB-referenced output sink `M_RCOS` (supplied by the unsensed `M_RCOP`) | 0.054 | 0.062 | +0.016 |
| `k2h` 50ma soft-start charge, `M_SSCHG` | 0.000 | 0.000 | +0.000 |
| `k2h` 50ma pass device, `M_PASS` (load + divider) | 50000.600 | 50000.600 | +0.000 |
| `k2h` 50ma feedback divider, `R_FB_A/B/C` | 0.576 | 0.576 | +0.000 |
| `k2h` 50ma bias return, `M_ENN` (reference + mirror) | 2.464 | 2.850 | +0.775 |
| `k2h` 50ma **Iq** | 24.000 | 25.400 | +2.800 |
(The 2.97 V and 3.30 V cells are the branch current; the 3.63 V cell is its change from 2.97 V.)

## What moves with the resistor change (50 mA; each candidate minus `record`)

| branch | ff/125C/3.30V | fs/125C/3.63V | ll/125C/3.30V | ll/27C/3.63V | tt/27C/2.97V | tt/27C/3.30V | tt/27C/3.63V |
|---|---|---|---|---|---|---|---|
| `dr013` reference branch, `R_BIAS` | +0.165 | +0.121 | +0.135 | -0.002 |
| `dr013` mirror branch, `M_BIASN2` -> `M_BIASP1` | +0.173 | +0.127 | +0.141 | -0.002 |
| `dr013` error-amplifier tail, `M_TAIL` | +0.259 | +0.192 | +0.215 | -0.003 |
| `dr013`   `M_IN1` (FB side) | +0.130 | +0.096 | +0.107 | -0.002 |
| `dr013`   `M_IN2` (VREF side) | +0.129 | +0.096 | +0.107 | -0.002 |
| `dr013`   `M_IN2S` (soft-start replica) | -0.000 | -0.000 | -0.000 | +0.000 |
| `dr013` EA output branch, `M_MIRP2` -> `M_MIR2` | +0.131 | +0.097 | +0.108 | -0.002 |
| `dr013` EA turnaround diode, `M_MIRP1` -> `M_MIR4` | +0.130 | +0.097 | +0.108 | -0.002 |
| `dr013` current-limit reference, `M_CLP` | +0.000 | +0.000 | +0.000 | +0.000 |
| `dr013` current-limit sense replica, `M_SENSE` | -0.000 | -0.000 | -0.000 | +0.000 |
| `dr013` thermal sense, `M_TSPS` | +0.038 | +0.027 | +0.028 | -0.000 |
| `dr013` thermal reference, `M_TSPR` | +0.122 | +0.091 | +0.098 | -0.002 |
| `dr013` thermal comparator VIN draw, `M_RCD1` + `M_RCD2` + `M_RCC1` + `M_RCC2` | +0.038 | +0.022 | +0.028 | -0.000 |
| `dr013`   of which the NB-referenced tail `M_RCTAIL` (`M_RCN1` + `M_RCN2`) | +0.038 | +0.022 | +0.028 | -0.000 |
| `dr013`   NB-referenced output sink `M_RCOS` (supplied by the unsensed `M_RCOP`) | +0.011 | +0.007 | +0.008 | -0.000 |
| `dr013` soft-start charge, `M_SSCHG` | +0.000 | +0.000 | +0.000 | +0.000 |
| `dr013` pass device, `M_PASS` (load + divider) | +0.000 | +0.000 | +0.000 | +0.000 |
| `dr013` feedback divider, `R_FB_A/B/C` | +0.000 | +0.000 | +0.000 | +0.000 |
| `dr013` bias return, `M_ENN` (reference + mirror) | +0.338 | +0.248 | +0.275 | -0.004 |
| `dr013` **Iq** | +1.100 | +0.700 | +0.800 | +0.000 |
| `k2h` reference branch, `R_BIAS` | -0.982 | -1.119 | -1.187 | -1.446 |
| `k2h` mirror branch, `M_BIASN2` -> `M_BIASP1` | +0.005 | -0.058 | -0.052 | -0.227 |
| `k2h` error-amplifier tail, `M_TAIL` | +0.007 | -0.088 | -0.079 | -0.335 |
| `k2h`   `M_IN1` (FB side) | +0.004 | -0.044 | -0.040 | -0.168 |
| `k2h`   `M_IN2` (VREF side) | +0.004 | -0.044 | -0.040 | -0.167 |
| `k2h`   `M_IN2S` (soft-start replica) | -0.000 | +0.000 | +0.000 | +0.000 |
| `k2h` EA output branch, `M_MIRP2` -> `M_MIR2` | +0.004 | -0.044 | -0.040 | -0.169 |
| `k2h` EA turnaround diode, `M_MIRP1` -> `M_MIR4` | +0.004 | -0.044 | -0.040 | -0.169 |
| `k2h` current-limit reference, `M_CLP` | +0.000 | -0.000 | -0.000 | -0.000 |
| `k2h` current-limit sense replica, `M_SENSE` | +0.000 | +0.000 | +0.000 | +0.000 |
| `k2h` thermal sense, `M_TSPS` | +0.001 | -0.013 | -0.011 | -0.046 |
| `k2h` thermal reference, `M_TSPR` | +0.003 | -0.041 | -0.036 | -0.157 |
| `k2h` thermal comparator VIN draw, `M_RCD1` + `M_RCD2` + `M_RCC1` + `M_RCC2` | -0.229 | -0.202 | -0.252 | -0.295 |
| `k2h`   of which the NB-referenced tail `M_RCTAIL` (`M_RCN1` + `M_RCN2`) | -0.229 | -0.202 | -0.252 | -0.295 |
| `k2h`   NB-referenced output sink `M_RCOS` (supplied by the unsensed `M_RCOP`) | -0.066 | -0.062 | -0.074 | -0.089 |
| `k2h` soft-start charge, `M_SSCHG` | +0.000 | +0.000 | +0.000 | +0.000 |
| `k2h` pass device, `M_PASS` (load + divider) | +0.000 | +0.000 | +0.000 | +0.000 |
| `k2h` feedback divider, `R_FB_A/B/C` | +0.000 | -0.000 | -0.000 | -0.000 |
| `k2h` bias return, `M_ENN` (reference + mirror) | -0.977 | -1.177 | -1.239 | -1.672 |
| `k2h` **Iq** | -1.300 | -1.700 | -1.800 | -2.900 |

## Reproduce

```bash
python3 sim/bin/bias-retopo-ledger.py --record-id 20261207-iq-ledger-968 --designs record,dr013,k2h
```

Every value is in `summary.json`; raw `klt sim` responses in `responses/<key>/klt.stdout`.
