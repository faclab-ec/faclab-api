# Verificación en dos pasos (guía para el cliente)

Desde la versión con la sesión S9.5, los **administradores** de cada empresa entran a Faclab con su
contraseña y un código de 6 dígitos que muestra una app de su teléfono. Así, una contraseña robada o
adivinada no basta para entrar. Cualquier otro usuario puede activarla también.

## Qué necesitas

- Un teléfono con una **app autenticadora**: Google Authenticator, Microsoft Authenticator, Authy u otra
  que muestre códigos de 6 dígitos que cambian cada 30 segundos. No necesita internet para dar el código.
- Un lugar seguro, fuera del teléfono, para guardar tus **códigos de recuperación**: un gestor de
  contraseñas, o una hoja impresa guardada bajo llave.

## Activarla

**Si eres administrador**, Faclab te la pide en tu primer ingreso, después de la contraseña:

1. Abre la app autenticadora y agrega una cuenta nueva («+», «Agregar cuenta» o «Escanear código QR»).
2. Escanea el código QR que muestra Faclab. Si no puedes escanearlo, elige «Ingresar una clave» en la app
   y escribe la clave que aparece debajo del QR.
3. La app muestra una cuenta **Faclab** con tu usuario y un código de 6 dígitos. Escríbelo en Faclab y
   pulsa **Activar**.
4. Faclab muestra **diez códigos de recuperación**, una sola vez. Cópialos o descárgalos y guárdalos en
   un lugar seguro. Marca «Los guardé en un lugar seguro» y pulsa **Ingresar**.

**Cualquier otro usuario** la activa desde el menú de su usuario → **Seguridad y sesiones** →
**Activar**: pide tu contraseña y sigue los mismos pasos.

Si tarda más de 10 minutos en configurarla durante el ingreso, Faclab vuelve a pedir la contraseña.

## Entrar

Después de la contraseña, abre la app y escribe el código que muestra la cuenta Faclab. Cada código sirve
**una sola vez** y dura unos 30 segundos: si se acaba de usar o ya cambió, espera el siguiente. Después
de varios intentos fallidos (de contraseña o de código), el usuario se bloquea 15 minutos.

Si la hora del teléfono está mal, los códigos no funcionan: deja la hora del teléfono en automática.

## Si cambias de teléfono

Antes de borrar la app del teléfono viejo: **Seguridad y sesiones → Desactivar** (pide tu contraseña y un
código), y luego **Activar** con el teléfono nuevo. Si eres administrador y la desactivas, Faclab te
pide configurarla de nuevo en tu próximo ingreso.

## Si pierdes el teléfono

1. En el ingreso, después de la contraseña, pulsa **«¿Perdiste el teléfono? Usa un código de
   recuperación»** y escribe uno de tus códigos de recuperación. Cada uno sirve una sola vez.
2. Ya dentro, en **Seguridad y sesiones**: desactívala (con tu contraseña y otro código de recuperación)
   y actívala con el teléfono nuevo. También puedes cerrar las sesiones que no reconozcas.

Si te quedan pocos códigos, en **Seguridad y sesiones → Nuevos códigos de recuperación** obtienes diez
nuevos; los anteriores dejan de servir.

## Si perdiste el teléfono y los códigos

Pide a **otro administrador de tu empresa** que la restablezca desde **Configuración → Usuarios**, en el
menú «⋯» de tu usuario: **Restablecer verificación en dos pasos**. Antes de hacerlo, te confirmará que
eres tú, en persona o por un teléfono que ya conoce. Tus sesiones se cierran y queda registrado en la
bitácora de auditoría. Desde ese momento entras solo con tu contraseña, y después:

- **Si eres administrador**, Faclab te pide configurar el teléfono nuevo en ese mismo ingreso.
- **Si tienes otro rol**, Faclab no te la pide: actívala de nuevo en **Seguridad y sesiones → Activar**.

Si eres el único administrador, o trabajas en varias empresas, escribe al soporte de Faclab: confirmará
tu identidad con los datos del contrato antes de restablecerla.

## Lo que Faclab nunca hará

Faclab **nunca te pedirá un código de la app ni un código de recuperación** por teléfono, correo o chat.
Esos códigos solo se escriben en la pantalla de ingreso de Faclab o en **Seguridad y sesiones**.
