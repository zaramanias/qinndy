# Privacidad y cookies
Actualizado: 12 de septiembre de 2026. Servicio: DocAgent.

## Responsable y contacto
**Uchet Raskhodov S.L.** — uchetraskhodov@gmail.com.

## Datos y finalidades
Tratamos nombre, email, identificador y fecha de registro, hash bcrypt de la contraseña, fotos de recibos, comercio/fecha/categoría/importe extraídos, gastos manuales y correcciones. También preguntas y respuestas del asistente, identificadores de sesión, actividad, hash del User-Agent del navegador, intentos de autenticación y códigos de verificación.

Se utilizan para acceso a la cuenta, verificación por email, almacenamiento, reconocimiento y clasificación de gastos, cálculos y asistencia. La prestación es necesaria para proporcionar el servicio solicitado; la protección del acceso responde al interés legítimo de seguridad del responsable. Recordar el acceso es opcional. Aceptar cookies no autoriza publicidad ni entrenamiento de modelos.

## Tratamiento y destinatarios
Apple Vision reconoce recibos en el servidor. Qwen3 local mediante Ollama recibe preguntas, historial limitado y datos de gastos preparados por la aplicación. No se envían fotos a Qwen3 ni a OpenAI. No está conectado ningún mecanismo de entrenamiento con conversaciones. La aplicación realiza los cálculos; las explicaciones pueden contener errores y deben contrastarse con los recibos. El asistente no modifica gastos por sí solo ni toma decisiones con efectos jurídicos.

«Local» significa el ordenador servidor, que puede pertenecer al operador. El proveedor SMTP configurado recibe el destinatario y el contenido del correo de verificación (Gmail SMTP es la configuración predeterminada). Si se activa la búsqueda de comercios, Brave Search recibe el nombre supuesto del comercio y el contexto de España, no la foto completa, la tabla de gastos ni el email de la cuenta. El nombre reconocido puede ser incorrecto. Los administradores autorizados pueden acceder a datos para mantenimiento y soporte. La interfaz limita el acceso a la cuenta del usuario.

Antes del lanzamiento público deben confirmarse las condiciones de proveedores, países de alojamiento y garantías para transferencias internacionales.

## Conservación y eliminación
Las cuentas, gastos e imágenes se guardan en el servidor sin borrado automático por antigüedad. Solicita la eliminación mediante el email de contacto. Borrar una fila no garantiza borrar su foto ni las copias de seguridad. No existe rotación automática de copias.

El historial reside en la sesión de la aplicación, limitado a los últimos 20 mensajes; se borra con «Borrar conversación», al cerrar sesión o al finalizarla. El tiempo del modelo en memoria no garantiza la eliminación de datos del ordenador. Las sesiones duran como máximo 7 días y caducan tras 30 minutos de inactividad. Los códigos son válidos durante 15 minutos; caducar no implica borrar inmediatamente el registro. Los intentos de autenticación de más de 24 horas se limpian en comprobaciones posteriores.

## Tus derechos
Cuando proceda, puedes solicitar acceso, rectificación, supresión, limitación, portabilidad, oposición o retirada del consentimiento mediante el contacto indicado. Puede requerirse verificar tu identidad. La retirada no afecta al tratamiento lícito anterior. Se aplican las condiciones y excepciones legales. Puedes reclamar ante la [AEPD](https://www.aepd.es/) u otra autoridad competente.

## Cookies y preferencias
Las cookies son registros del navegador, no fotos de recibos ni la base de gastos.

| Cookie | Finalidad | Duración |
| --- | --- | --- |
| docagent_session | Identificador aleatorio para recordar el acceso tras aceptarlo e iniciar sesión | Hasta 7 días; se elimina al salir o rechazar |
| docagent_cookie_consent | Recuerda aceptación o rechazo | 180 días |
| docagent_language | Recuerda el idioma seleccionado | 180 días |
| _streamlit_xsrf | Protección técnica contra falsificación de solicitudes, si está activada | Sesión del navegador |

«Aceptar» permite recordar el acceso. «Rechazar» permite usar el servicio sin recordar el acceso tras actualizar. La cookie de preferencias guarda también el rechazo. Las cookies técnicas de seguridad son independientes. El idioma se guarda al cambiarlo. La implementación propia no incorpora cookies publicitarias ni herramientas de analítica web de terceros.

Usa «Cambiar preferencias de cookies» para cambiar tu elección. Rechazar elimina la cookie de acceso; la sesión abierta puede continuar. Puedes borrar cookies desde los ajustes del navegador; esto no elimina los gastos del servidor. Bloquear cookies técnicas puede afectar al servicio. Las cookies de acceso y preferencias son HttpOnly y Secure en HTTPS; el desarrollo en localhost puede usar HTTP.

## Estado del documento
Describe la implementación actual. Antes del lanzamiento público deben añadirse la dirección del responsable, las condiciones confirmadas de proveedores y los plazos de borrado y de copias de seguridad. Se actualizará si cambia el tratamiento.
