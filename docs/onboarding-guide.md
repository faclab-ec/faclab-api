# Guía de alta de empresas (para operadores de la plataforma)

Cómo dar de alta una ferretería y dejarla facturando en el ambiente de pruebas del SRI, y cómo pasarla a
producción. Sesión S8.5; decisiones en [ADR-0013](architecture/ADR/0013-operadores-de-plataforma-y-consola.md).

## 1. Quién es operador

El equipo de Faclab entra a la consola de plataforma (`/platform` en la web) con un usuario que tiene
una fila en `platform_operators`. Un operador **no pertenece a ninguna empresa**
([ADR-0013](architecture/ADR/0013-operadores-de-plataforma-y-consola.md)): es un usuario global sin
membresías. Se administra con la CLI, en el servidor, nunca por HTTP:

```bash
make platform args="operator-create --username ana --email ana@faclab.ec --full-name 'Ana Pérez' --by <quien lo hace>"
make platform args="operator-add --username ana --by <quien lo hace>"
make platform args="operators"
make platform args="operator-remove --username ana --by <quien lo hace>"
```

- **`operator-create`** crea el usuario, sin empresa, y lo hace operador. Así nace el **primer
  operador** de una plataforma recién instalada, que todavía no tiene ningún usuario. La contraseña se
  pide dos veces en la terminal, sin mostrarla (en un script, la variable `OPERATOR_PASSWORD`; nunca
  como argumento). Cumple la política de contraseñas y no es temporal: el operador la elige porque no
  tiene una empresa donde cambiarla. Si el usuario o el correo ya existen, no crea nada.
- **`operator-add`** hace operador a un usuario que ya existe (o reactiva a uno que se quitó).

En producción, desde la imagen: `stack.sh compose run --rm --no-deps core-migrate python -m
src.platform_console.cli operator-create ...` (el README de producción de faclab-infra).

El operador entra con su contraseña y, siempre, un código de su app autenticadora (S9.5): la consola
no acepta un ingreso sin segundo factor. El token dura 15 minutos y no se renueva: al vencer, se
ingresa de nuevo. Quitar a un operador rige de inmediato.

Su cuenta se maneja desde la propia consola, sin empresa: **Mi cuenta** (`/platform/account`) cambia la
contraseña, genera códigos de recuperación nuevos y cambia de app autenticadora (rutas
`/api/platform/account/...`). Cambiar la contraseña cierra las sesiones que tenga en empresas; el token
de la consola sigue hasta que vence. Si pierde el teléfono y sus códigos, otro operador le restablece el
segundo factor con la CLI (sección 5).

La consola no acepta una contraseña temporal (`PASSWORD_CHANGE_REQUIRED`). Un operador nunca la tiene
(`operator-create` y `password-reset` piden una definitiva y ninguna empresa puede restablecer la de un
operador); solo el administrador nuevo de una empresa, que primero la cambia al ingresar a ella.
`operator-add` avisa si el usuario todavía tiene una.

### El segundo factor del operador

1. Instala en el teléfono una app autenticadora (Google Authenticator, Microsoft Authenticator, Authy u
   otra que use códigos de 6 dígitos).
2. En el primer ingreso a `/platform`, después de la contraseña, la consola muestra un código QR y la
   clave para escribirla a mano. Escanéalo con la app y escribe el código que muestra.
3. La consola muestra **diez códigos de recuperación**, una sola vez. Guárdalos fuera del teléfono (en el
   gestor de contraseñas del equipo o impresos en un lugar seguro). Cada uno sirve una vez, en lugar del
   código de la app.
4. Desde entonces, cada ingreso pide la contraseña y un código. Un operador que además trabaja en una
   empresa también lo da al entrar a ella.

Si pierde el teléfono, entra con un código de recuperación y, desde **Mi cuenta → Cambiar de app
autenticadora**, confirma con la contraseña y otro código de recuperación: la consola se cierra y el
siguiente ingreso muestra el QR para el teléfono nuevo. Si perdió también los códigos, otro operador lo
restablece con la CLI (sección 5).

## 2. Alta de la empresa (consola)

1. **Empresas → Nueva empresa**: RUC (13 dígitos), razón social, el usuario y correo del administrador,
   y opcionalmente la dirección de la matriz, el plan y los días de prueba.
2. La plataforma crea la empresa, a su administrador, la sucursal matriz `001` con su punto de emisión
   `001`, la bodega `BOD-001`, la ubicación `GENERAL`, la caja `CAJA-01`, la lista de precios general,
   las unidades de medida más usadas en ferretería (`und`, `par`, `jgo`, `m`, `m2`, `m3`, `kg`, `lb`,
   `L`, `gal`, cada una con sus decimales) y la suscripción. La importación de productos ya puede usar
   esas unidades; las que falten se crean en **Catálogo → Unidades de medida**.
3. La **contraseña temporal** del administrador se muestra una sola vez: entrégala por un canal seguro.
   Debe cambiarla al ingresar. Si el usuario ya existía, ingresa con la contraseña de siempre.
4. Como administrador, en su primer ingreso configura la **verificación en dos pasos** (S9.5): una app
   autenticadora en su teléfono y sus diez códigos de recuperación. Envíale la
   [guía para el cliente](segundo-factor-guia.md) junto con la contraseña temporal.

El alta es idempotente por RUC: repetirla completa lo que haya quedado a medias.

## 3. Lo que hace el administrador de la empresa

Con su usuario entra a **Configuración → Puesta en marcha** y sigue los pasos:

| Paso | Qué es | Obligatorio |
|---|---|---|
| Perfil fiscal | RUC, razón social, dirección de la matriz, régimen | Sí |
| Certificado de firma | El `.p12` de la empresa (del mismo RUC) | Sí |
| Sucursales y puntos de emisión | Cada establecimiento del SRI | Sí (la matriz ya viene) |
| Cajas del punto de venta | Terminales por sucursal | Sí (`CAJA-01` ya viene) |
| Usuarios | Cajeros, gerentes | No |
| Importación inicial | Productos, clientes, proveedores, saldos | No |
| Secuenciales iniciales | Solo si viene de otro sistema | No |
| Verificación en pruebas | Facturación lista y una factura de prueba autorizada por el SRI | Sí |
| Paso a producción | Cambia al ambiente real del SRI | Sí, al final |

Cada paso se marca solo cuando está hecho: el asistente no guarda nada aparte, así que se puede dejar y
retomar, y lo hecho en otras pantallas cuenta. **El asistente nunca muestra contraseñas**: la del
certificado solo se escribe al subirlo. Cada pantalla que abre el asistente ofrece **Volver a Puesta en
marcha**.

### El certificado de firma

Se sube desde **Certificados Digitales** o desde el mismo **Perfil fiscal** (botón **Subir
certificado**). Pide el archivo `.p12` y la contraseña que la entidad certificadora entregó con él (no la
de Faclab). Un archivo que no es un certificado, una contraseña equivocada, un certificado vencido o de
otro RUC se explican bajo el campo que hay que corregir.

- Si la empresa **no tiene un certificado vigente** (ninguno elegido, o el elegido venció o se borró), el
  que se sube **queda en uso** de inmediato: las facturas que esperaban un certificado se emiten solas.
- Si **tiene uno vigente**, el nuevo no lo reemplaza solo. Para renovarlo antes de que venza, se sube
  desde el Perfil fiscal, que lo deja elegido en el formulario, y se guarda el perfil.

### Secuenciales iniciales

Solo para una empresa que ya facturaba electrónicamente con otro sistema. El SRI rechaza un número que
ya autorizó en el mismo establecimiento, punto de emisión y tipo de comprobante, así que hay dos
opciones:

1. **Seguir con el mismo punto de emisión.** En **Configuración → Secuenciales**, **Ajustar** en la
   fila de ese punto y documento (factura y nota de crédito numeran aparte), con el número que sigue al
   último que emitió el sistema anterior. El secuencial nunca retrocede.
2. **Empezar en un punto de emisión nuevo**, que numera desde 1 sin ajustar nada. Si el sistema
   anterior usaba `001-001`:
   1. En **Sucursales**, abrir la matriz `001` y agregar el punto de emisión `002`.
   2. En la misma pantalla, editar la caja `CAJA-01` y elegir el punto `002`.
   3. La siguiente factura de esa caja sale `001-002-000000001`.

En los dos casos el establecimiento tiene que estar abierto en el RUC de la empresa. Conviene decidirlo
con el contador de la empresa.

### La factura de prueba

Con el perfil y el certificado listos, **Emitir factura de prueba** envía una factura de 1 centavo al
consumidor final por todo el flujo (firma, recepción, autorización) contra el ambiente de pruebas del SRI.
No es una venta de core ni se le avisa a core; usa el primer punto de emisión (`001-001`). Si el SRI la
rechaza se muestra el motivo. Si un intento no se completa (por ejemplo, el SRI no responde), sigue en
proceso: el asistente dice por qué, cuándo se reintenta sola y su referencia para soporte, y ofrece
**Reintentar ahora**.

### El paso a producción

Solo se activa con una factura de prueba autorizada. Pide **escribir el RUC de la empresa** y aceptar;
queda registrado con quién lo hizo (tabla `issuer_audit` de faclab-invoicing, que no se puede editar ni
borrar). Al pasar: la factura de prueba se olvida y los números que usó **vuelven al contador** (si
siguen siendo los últimos), de modo que la primera factura real toma el número que el asistente dejó
fijado. No hay forma de volver al ambiente de pruebas. Un servidor con `NODE_ENV` distinto de
`production` (local) rechaza el paso con `ENVIRONMENT_NOT_ALLOWED`.

## 4. Suspender, reactivar y cambiar el plan (consola)

- **Suspender**: nadie de la empresa puede ingresar ni renovar la sesión, y sus sesiones se cierran
  (los access tokens ya emitidos duran hasta 15 minutos). Pide confirmación y un motivo opcional.
  Queda en la bitácora de la empresa.
- **Reactivar**: la empresa vuelve a poder ingresar.
- **Plan y estado de la suscripción**: cambia el plan y el estado (`trial`, `active`, `suspended`,
  `cancelled`; los dos últimos y una prueba vencida dejan la empresa en solo lectura, S8.4).
- El detalle de la empresa muestra su uso contra los límites del plan y su facturación según core:
  facturas autorizadas, pendientes y rechazadas, ventas sin factura, diferencias abiertas y comprobantes
  del mes. El certificado y el perfil fiscal los ve el administrador de la empresa.

## 5. Si algo falla

- `PLATFORM_CONSOLE_ENABLED=false` oculta toda la consola (503); no afecta a ninguna empresa.
- La contraseña de un operador es la de su usuario global: si la recuerda, la cambia él mismo desde
  **Mi cuenta** en la consola. Ninguna empresa puede restablecerla (409 `USER_IS_PLATFORM_OPERATOR`, S9.3;
  [auth-spec.md](auth-spec.md)). **Si la olvidó**, la restablece el soporte de Faclab con la CLI:

  ```bash
  make platform args="password-reset --username ana --by <quien lo hace>"
  ```

  Pide la contraseña nueva dos veces (o la lee de `OPERATOR_PASSWORD`, nunca de un argumento): lo ideal es
  que la escriba el propio operador en la terminal. Cumple la política de contraseñas y es definitiva (la
  consola no acepta una temporal). Cierra todas sus sesiones, borra los intentos fallidos (entra de
  inmediato aunque estuviera bloqueado) y queda en la bitácora de cada empresa del usuario
  (`user.password_reset`) y en el log (`operator_password_reset`). Solo sirve para operadores, activos o
  no; la contraseña de cualquier otro usuario la restablece el administrador de su empresa. **No toca el
  segundo factor** (ASVS 6.4.3): si también perdió el teléfono, se usa además `two-factor-reset`. Antes de
  restablecerla, confirma quién la pide igual que con el segundo factor (abajo).
- **Restablecer un segundo factor** (S9.5) cuando alguien perdió el teléfono y sus códigos de
  recuperación. Lo hace el administrador de su empresa desde **Usuarios → Restablecer verificación**;
  le toca al soporte de Faclab, con la CLI, cuando es un operador, el único administrador de su empresa
  o un usuario de varias empresas:

  ```bash
  make platform args="two-factor-reset --username ana --by <quien lo hace>"
  ```

  Borra el factor y los códigos, cierra todas sus sesiones y queda en la bitácora de cada empresa del
  usuario (`user.two_factor_reset`) y en el log (`two_factor_reset`). En su próximo ingreso configura el
  teléfono nuevo.

  **Antes de restablecerlo, confirma que quien lo pide es el dueño del usuario** (ASVS 6.4.4): quien
  pide el reseteo es justo quien un atacante con la contraseña robada fingiría ser. Llama al número que
  la empresa tiene registrado (el del contrato, no uno que venga en el pedido), o confírmalo en persona o
  por videollamada con su cédula; para un operador, con otro operador que lo conozca. Nunca solo por el
  correo o el chat desde el que llegó el pedido. En `--by` va quién lo hace; anota aparte cómo se confirmó.
- `AUTH_TWO_FACTOR_ENABLED=false` deja de pedir el código en las empresas (rollback) sin borrar las
  altas; la consola lo sigue pidiendo.
- Pasar a producción por error no se deshace desde la consola: hay que corregirlo en la base de
  faclab-invoicing (`issuers.environment`) y anotarlo.
