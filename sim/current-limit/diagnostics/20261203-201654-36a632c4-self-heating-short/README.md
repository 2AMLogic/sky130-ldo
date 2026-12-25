# Correction to the December 3 supply-current campaign

The 495 points in this directory measured total input current through `VVIN`.
The `i_pass_a` and `p_pass_w` trace columns therefore include regulator bias.
The derived interruption, reapplication and thermal-cycle claims in
`record.md` and `result.json` are withdrawn for all five corners.

The circuit requests, responses and point records are preserved here for
replay. The corrected campaign uses a 0 V probe in series with the XM_PASS
drain and grades the measured branch currents on the reachable thermal
trajectory. Corrected evidence is available for the `ss` corner at
3.63 V. [Drain-probe record](../20261203-233419-287672ba-self-heating-short-drain-probe/record.md)
