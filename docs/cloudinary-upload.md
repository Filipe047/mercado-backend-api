# Upload de fotografias de produtos — Cloudinary

## Decisões implementadas

- O browser pede ao FastAPI uma assinatura autenticada por Bearer; o `API_SECRET` fica exclusivamente no backend.
- A chamada directa do browser usa o endpoint `https://api.cloudinary.com/v1_1/<cloud_name>/image/upload` e envia a assinatura para `timestamp`, pasta fixa `mercado/products`, `public_id` aleatório e `allowed_formats=jpg,png,webp`.
- Depois do upload, o browser envia `secure_url`, `public_id`, timestamp e token associado ao produto ao endpoint autenticado de confirmação. O backend valida host HTTPS, cloud name, pasta, public ID, formato, prazo e HMAC do token antes de persistir `image_url`.
- O cadastro e o PATCH do produto não aceitam `imageUrl` arbitrária. A galeria usa dimensões uniformes e `object-fit: cover`.
- O formulário limita a selecção a JPG/PNG/WebP e 5 MB para experiência de utilização. **Esse tamanho é uma validação no browser, não um limite de segurança imposto por request/preset no Cloudinary**; a referência oficial afirma que upload presets não suportam limite de tamanho por preset. Para imagens públicas submetidas por utilizadores não confiáveis, deve ser adicionada uma verificação server-side do asset ou uma transformação/preset de entrada compatível com a conta Cloudinary.

## Referências oficiais consultadas

- Assinaturas de autenticação e montagem de parâmetros: https://cloudinary.com/documentation/authentication_signatures
- Upload de ficheiros a partir do browser com assinatura gerada pelo backend: https://cloudinary.com/documentation/client_side_uploading
- Parâmetros do endpoint REST de upload, incluindo `allowed_formats`: https://cloudinary.com/documentation/image_upload_api_reference_upload
- Upload presets; inclui a observação de que não existe limite de tamanho por preset e recomenda validação do lado cliente: https://cloudinary.com/documentation/upload_presets
