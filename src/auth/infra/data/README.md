# Contraseñas comunes y filtradas (S9.4)

La política de contraseñas (`src/auth/domain/passwords.py`) rechaza las que están en estas listas
(ASVS 6.2.4 y, sin consultar servicios externos, 6.2.12). Nunca se manda una contraseña a ningún lado
para comprobarla.

| Archivo | Qué es |
|---|---|
| `common-passwords.txt.gz` | Las contraseñas de las tres listas de SecLists de abajo, normalizadas (sin tildes, en minúsculas), de 4 caracteres o más, sin repetir: 96.790 |
| `common-passwords-ec.txt` | Palabras de Ecuador y del rubro que esas listas no traen, escritas a mano |

## Origen

[SecLists](https://github.com/danielmiessler/SecLists), licencia MIT (Copyright (c) 2018 Daniel Miessler),
commit `913b327317496d062bcc7cace524aaad8a693be2` (2026-11-30), carpeta `Passwords/Common-Credentials/`:

| Lista | Líneas | SHA-256 |
|---|---|---|
| `xato-net-10-million-passwords-100000.txt` (las 100.000 más usadas de 10 millones filtradas) | 100.000 | `1472aafa2561df5e3293aee252aee3ca660c12b399a283cf808bb01b39be388b` |
| `Language-Specific/Spanish_Pwdb_common-password-list-top-150.txt` | 150 | `46cda56105d02a06a02155619a62eed89f2c4879bea45828907bcea3a6ec7a72` |
| `Language-Specific/Spanish_1000-common-usernames-and-passwords.txt` | 716 | `a0d27d098be0710173f1d5e2fe11cf6c461e3d0d9b94a4f372649a636adfdc15` |

`common-passwords.txt.gz` resultante: SHA-256 `d5e61fcd3c5359452a01fa6ba0452560794267d515bd95acceb6418e9d5dc5be`.

## Actualizarla

```bash
SHA=<commit de SecLists>
B="https://raw.githubusercontent.com/danielmiessler/SecLists/$SHA/Passwords/Common-Credentials"
mkdir -p /tmp/seclists && cd /tmp/seclists
curl -sSfO "$B/xato-net-10-million-passwords-100000.txt"
curl -sSfO "$B/Language-Specific/Spanish_Pwdb_common-password-list-top-150.txt"
curl -sSfO "$B/Language-Specific/Spanish_1000-common-usernames-and-passwords.txt"
cd - && .venv/bin/python -m scripts.common_passwords /tmp/seclists/*.txt
```

Después, anota aquí el commit y las sumas nuevas. La misma entrada da el mismo archivo (gzip con `mtime` 0).
