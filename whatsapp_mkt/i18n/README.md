# Internacionalização (i18n) — Whats MKT

## Estado atual

Todo o texto do módulo (rótulos de campo, menus, mensagens de erro,
templates de PDF/e-mail) já está escrito **nativamente em português
do Brasil** — não existe uma etapa de "tradução" pendente para esse
idioma, porque é a língua original em que o módulo foi escrito.

## Como gerar tradução para OUTRO idioma (ex: inglês, espanhol)

Este módulo **não vem com arquivos `.po` pré-traduzidos** para outros
idiomas — isso só faz sentido no dia em que o módulo for distribuído
para alguém que não lê português. Quando esse dia chegar, o caminho
correto é o mecanismo nativo do próprio Odoo (não precisa editar
código):

1. Configurações ▸ Traduções ▸ Exportar Tradução
2. Selecione o módulo **Whats MKT** e o idioma de destino
3. Isso gera um arquivo `.pot`/`.po` com todas as strings do módulo
   já identificadas — inclusive as que vêm de `string=`/`help=` nas
   views e de `_()` no Python
4. Traduza o arquivo (manualmente ou com uma ferramenta de tradução
   de `.po`) e reimporte pelo mesmo menu

## Por que não geramos o `.pot` aqui

Gerar um arquivo `.pot` tecnicamente correto exige rodar a ferramenta
de extração do próprio Odoo (`odoo-bin ... --i18n-export`) contra uma
instância real do banco, porque ela precisa resolver os termos que só
existem em tempo de execução (nomes de campos herdados, strings vindas
de outros módulos, etc.). Um arquivo `.pot` escrito à mão correria o
risco de ficar incompleto ou incorreto — preferimos deixar essa etapa
para quando for genuinamente necessária, usando a ferramenta certa,
em vez de entregar algo que parece pronto mas não é confiável.
