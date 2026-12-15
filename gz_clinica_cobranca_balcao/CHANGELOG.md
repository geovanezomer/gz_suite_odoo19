# Changelog

Formato conforme `VERSIONAMENTO.md`: `19.0.MAJOR.MINOR.PATCH`.

## 19.0.1.0.0 — 2026-11-11 (pacote 0811n, grupo D: Cobrar no balcão — PRD-1/2/3, decisão Q13)

Módulo novo (ponte `gz_clinica` × `gz_emissao_rapida`, `auto_install`).

- Botão "Cobrar no balcão" na consulta (cabeçalho e bloco da fatura) e "Cobrar" na linha da Sala de espera:
  janela com as linhas a cobrar, o total, a forma de pagamento (as configuradas na emissão rápida da unidade)
  e nota fiscal ou só recibo. Confirmar recebe pelo `gz.emissao.registro.gz_processar`, cria a fatura com as
  linhas do atendimento (titular, preço copiado), baixa a pendência e anexa o comprovante à consulta.
- Funciona sem o direito de Faturamento: recepção, gestor da clínica ou faturista, e só na unidade ativa da
  consulta; a conferência vem antes do `sudo`.
- Uma cobrança só: trava da consulta, releitura do pendente, janela que já cobrou devolve o mesmo comprovante,
  janela aberta antes de outra cobrar recusa; linhas mudadas depois de abrir a janela recusam.
- O teto de valor da tela pública não vale no balcão (o valor vem da linha, não é digitado).
- Operador da emissão rápida por usuário e unidade, criado ARQUIVADO (`gz_usuario_id`): diz quem cobrou e não
  abre a rota pública.
- "Falta cobrar hoje · R$ X" e "Falta cobrar (7 dias anteriores)" na faixa "Precisa de ação" do Painel da
  recepção (a aba tem de 6 a 8 cartões por desenho), só nas unidades com o financeiro da clínica ligado; o clique
  abre a lista com o botão "Cobrar" na linha.
- Comprovante em PDF que falha depois do recebimento não desfaz a cobrança: o aviso vai para a consulta.
