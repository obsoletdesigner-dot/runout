"""Aviso de responsabilidad obligatorio (ver docs/bin_cue_spec.md, sección 2).

Se define una sola vez y se usa con tr() tanto en el diálogo de confirmación
de la UI como en la Hoja PQ, para que las dos copias no puedan desincronizarse.
"""
from ...i18n import N_

DISCLAIMER = N_(
    "LIABILITY NOTICE: runout generates a BIN/CUE master image according to the "
    "technical parameters and metadata entered by the user, guaranteeing bit-exact "
    "integrity of the audio samples provided. However, full acoustic audits, "
    "verification of pauses, ISRC/UPC codes and final master approval before "
    "industrial replication or duplication are the exclusive responsibility of the "
    "user or mastering engineer.")
