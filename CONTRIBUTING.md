# Contribuindo com o nfse-nacional-cli

Obrigado por considerar contribuir! Este é um projeto pequeno e utilitário — o objetivo é manter o escopo enxuto: baixar PDF e XML de NFS-e do Emissor Nacional de forma confiável.

## Antes de abrir uma issue ou PR

- **Nunca inclua** certificados (`.pfx`), senhas, CNPJs/CPFs reais, chaves de acesso completas ou qualquer dado fiscal real em issues, PRs, prints ou logs. Se for compartilhar uma resposta da API para debug, anonimize CNPJ, nomes e chave de acesso antes.
- Descreva o ambiente (versão do Python, sistema operacional) e o comando exato executado.
- Se possível, rode com `--debug` e inclua os arquivos relevantes de `./debug/` **já anonimizados**.

## Reportando bugs

Abra uma issue descrevendo:

1. O que você esperava que acontecesse.
2. O que de fato aconteceu (mensagem de erro completa, se houver).
3. Passos para reproduzir.

Mudanças na API oficial da ADN (novos campos, novos endpoints, mudança de schema) são especialmente úteis de reportar, já que parte da documentação pública é incompleta e este projeto foi construído observando respostas reais da API.

## Propondo mudanças

1. Abra uma issue descrevendo o problema/proposta antes de investir tempo em um PR grande — evita retrabalho caso a abordagem precise de ajuste.
2. Fork o repositório e crie uma branch a partir de `main`.
3. Mantenha o PR focado em uma única mudança lógica.
4. Teste manualmente contra a API real antes de abrir o PR (não há mocks/fixtures da API no projeto hoje) e descreva no PR como você testou.
5. Atualize o `README.md` se a mudança afetar configuração, uso ou comportamento observável.

## Estilo de código

- Python simples, sem frameworks extras — o projeto é intencionalmente um único script.
- Prefira nomes e comentários em português, seguindo o padrão já usado no código (o domínio — NFS-e, DANFSe, tomador, prestador — já é em português).
- Evite adicionar dependências novas sem necessidade clara.

## Dúvidas

Abra uma issue com a tag `question`.
