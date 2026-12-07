# ADR-0006: Contratos de eventos versionados y pruebas de contrato

- **Estado:** aceptado (2026-10-15, implementado en S1.6; `sales.confirmed` v2 con empresa en S2.8;
  v3 y `credit_notes.requested` v2 con cantidades decimales en S5.1; excepción hasta el piloto en
  S5.5; todos los mensajes consolidados en v1 el 2026-12-07)
- **Relacionado:** [ADR-0005](0005-kafka-outbox-y-consumidores-idempotentes.md), [ADR-0009](0009-webhooks-firmados.md)

## Contexto

`sales.confirmed` no tiene versión. El core envía campos nulos que facturación rechaza (G-08), y
ninguna prueba detecta esa incompatibilidad (G-76). Además, el mensaje tendrá que llevar empresa,
establecimiento y punto de emisión en la Etapa 2.

## Decisión

1. **Envelope común** para todos los mensajes entre servicios:

   ```json
   {
     "event_id": "uuid",
     "event_type": "SaleConfirmed",
     "schema_version": 1,
     "occurred_at": "2026-10-14T15:04:05Z",
     "tenant_id": "uuid",
     "aggregate_id": 123,
     "payload": { "...": "..." }
   }
   ```

   `tenant_id` se agrega en la versión que acompaña a S2.8. Los headers de Kafka llevan `traceparent`
   y `tracestate` (ya existe), y `faclab-tenant-id` para enrutar y observar sin leer el cuerpo.
2. **Fuente de verdad**: JSON Schema por evento y versión en `faclab-core/contracts/events/`
   (por ejemplo, `sales.confirmed/v1.schema.json`), junto a mensajes de ejemplo válidos y casos
   límite (cliente sin email, consumidor final).
3. **Pruebas de contrato**:
   - El core valida contra el esquema los mensajes que realmente produce.
   - Facturación valida sus esquemas zod contra los ejemplos.
   - Los dos CI usan los mismos archivos: facturación guarda una copia de `contracts/` fijada a un
     commit del core (`contracts/source.json`), la actualiza con `npm run contracts:sync -- <ref>` y
     su CI hace checkout del core en ese commit para comprobar que la copia es idéntica.
4. **Compatibilidad**:
   - Agregar campos opcionales no cambia la versión.
   - Renombrar o quitar campos, cambiar tipos u obligar un campo nuevo crea `schema_version` + 1.
   - El productor publica la versión nueva solo cuando el consumidor ya acepta ambas. El orden de
     despliegue va en cada PR.
   - Un mensaje sin `schema_version` es anterior a v1 y se lee como v1. Una versión desconocida no se
     procesa: facturación la envía a su cola de mensajes fallidos y el core la registra y la descarta.
   - Los esquemas son cerrados (`additionalProperties: false`) para que el productor no publique
     campos sin documentarlos; los consumidores ignoran los campos que no conocen.
5. **Campos nulos**: el contrato declara explícitamente qué campos aceptan `null`. Facturación no
   rechaza clientes sin email, teléfono o dirección; usa los valores que exige el SRI cuando faltan.

## Consecuencias

- Se corrige G-08 en S1.6.
- `invoices` v1 versiona el mensaje tal como existía (camelCase, sin `payload`) y agrega
  `schema_version`; adoptar el envelope completo será su v2.
- Los payloads de webhooks públicos (ADR-0009) reutilizan el mismo esquema de versionado, pero son
  contratos distintos (no se expone el evento interno tal cual).

## Implementación de la v2 de `sales.confirmed` (S2.8, 2026-10-21)

- `tenant_id` va en el sobre, como dice el punto 1, y el payload agrega `issuer_ruc`,
  `establishment_code`, `establishment_address` (nulable), `emission_point_code` y `sale_number`
  (nulable). Los campos nuevos son obligatorios, así que es una versión nueva:
  `contracts/events/sales.confirmed/v2.schema.json`.
- Los ejemplos pasan a `examples/v<n>/` y los cambios de cada versión, con su orden de despliegue, a
  `contracts/CHANGELOG.md`.
- Facturación acepta v1 y v2. v1 solo se factura en desarrollo, con la empresa de
  `SALES_V1_TENANT_ID`; en producción va a la DLQ. Por eso volver el core a v1 solo sirve en
  desarrollo: en producción hay que revertir el par.
- La clave de los mensajes es el `tenant_id` (ADR-0005). `invoices` sigue en v1: la empresa viaja en
  el header `faclab-tenant-id` y en la clave, no en el cuerpo cerrado.

## Implementación de las notas de crédito (S4.5, 2026-11-02)

- `credit_notes.requested` v1 y `credit_notes.results` v1 son los primeros mensajes que nacen con el
  envelope completo del punto 1, en ambas direcciones.
- El resultado de una nota tiene tópico propio en lugar de una v2 de `invoices`: `invoices` sigue en v1 y
  sin envelope, y un `InvoiceAuthorized` de una nota marcaría la venta como facturada.
- El pedido no lleva comprador, número ni fecha de la factura: facturación es dueña de esos datos y los
  toma de su documento (`invoice_id`). Así el receptor de la nota siempre es el de la factura.

## Implementación de las cantidades decimales (S5.1, 2026-11-07)

- `items[].quantity` pasa de entero JSON a texto decimal con hasta seis decimales (`"2.500000"`), como
  los montos: es un cambio de tipo, así que hay versiones nuevas, `sales.confirmed` v3 y
  `credit_notes.requested` v2. Seis decimales es lo que admite `cantidad` en el XML 1.1.0 del SRI.
- Facturación acepta v3, v2 y v1 de `sales.confirmed` y v2 y v1 de `credit_notes.requested`. Las
  facturas que ya guardó conservan la cantidad numérica; las dos formas se escriben en el XML con
  `formatDecimal6`, como texto y sin pasar por un float.
- Despliegue: facturación, después el core (que publica las versiones nuevas), después la web. Volver
  el core atrás publica de nuevo v2 y v1, que facturación sigue aceptando, siempre que el downgrade de
  la base no encuentre cantidades fraccionarias.

## Excepción hasta el piloto (S5.5, 2026-11-11)

Mientras ninguna empresa use la plataforma en producción, un cambio incompatible se hace sobre la
versión vigente en lugar de crear `schema_version` + 1. No hay mensajes reales en vuelo ni un
consumidor desplegado que proteger: core e invoicing se despliegan juntos, y el outbox y los mensajes
fallidos locales se vacían o se reprocesan. Las pruebas de contrato siguen validando los dos lados
con los mismos esquemas. Desde el piloto vuelve a regir el punto 4 sin excepciones.

- Primera aplicación: `sales.confirmed` v3 admite `CREDIT` en `payments[].method` y `term_days` en
  ese pago (S5.5). Detalle y orden de despliegue en `contracts/CHANGELOG.md`.

## Consolidación en v1 (2026-12-07)

Antes del piloto, todos los contratos vuelven a una sola versión inicial, **v1**, con la forma
vigente: la v3 de `sales.confirmed` y la v2 de `credit_notes.requested` pasan a ser su v1, y se borran
los esquemas, los ejemplos y el código de las versiones anteriores (en facturación, las conversiones
de v1 y v2 y `SALES_V1_TENANT_ID`). Las secciones de implementación de arriba quedan como historia.

- Se quitan las tolerancias para mensajes viejos: `branch_id` y `construction_material_code` son
  obligatorios en los dos mensajes del core, `invoices` solo admite sus dos resultados
  (`InvoiceAuthorized` e `InvoiceRejected`), y `reason` va siempre en el rechazo.
- **Ya no rige** «un mensaje sin `schema_version` se lee como v1» (punto 4): el campo es obligatorio
  y su ausencia se trata como una versión desconocida.
- `invoices` sigue sin el envelope completo del punto 1; adoptarlo será su v2.
- Como `schema_version: 1` cambia de significado, core y facturación se despliegan juntos y cada uno
  exige la versión nueva del otro en la matriz de compatibilidad de faclab-infra. Detalle en
  `contracts/CHANGELOG.md`.
- La excepción hasta el piloto sigue vigente; desde el piloto, cada cambio incompatible vuelve a
  crear `schema_version` + 1 a partir de esta v1.
