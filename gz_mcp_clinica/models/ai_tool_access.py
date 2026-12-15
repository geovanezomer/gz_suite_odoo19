# -*- coding: utf-8 -*-
"""Libera os modelos de configuração da clínica, sem pisar no que existe.

**Por que não `<record>` no XML.** `ai.tool.access` tem
`unique(model_id)` — um registro por modelo. Se alguém já configurou o
acesso de `gz.clinica.procedimento` pela interface, o `<record>` tenta
inserir de novo e a instalação aborta com `UniqueViolation`.

Foi o que aconteceu no deploy de 30/08/2026: o `gz_clinica` atualizou
inteiro e o `gz_mcp_clinica` derrubou o carregamento no último passo.

**E o que já existe manda.** Se o administrador restringiu um modelo
que este módulo liberaria, sobrescrever desfaria a decisão dele sem
aviso — e ele descobriria quando o MCP escrevesse onde não devia.

Por isso: cria o que falta, respeita o que existe, e registra no log a
diferença.
"""
import logging

from odoo import api, models

_logger = logging.getLogger(__name__)

#: Modelos de CONFIGURAÇÃO da clínica e o que o MCP pode neles.
#:
#: A fronteira, decidida em 30/08/2026: ler, criar, editar e excluir o
#: que NÃO é registro médico nem dado sensível de paciente.
#:
#: O que NÃO está aqui é tão importante quanto o que está.
#: `gz.clinica.consulta`, `triagem`, `odontograma`, `prescricao` e
#: `exame` (o PEDIDO) ficam de fora: a allowlist é por modelo, não por
#: campo, e liberar a consulta liberaria os campos SOAP, o CID e a
#: evolução — o prontuário inteiro.
#: Escrita nos modelos de CONFIGURAÇÃO da clínica.
#:
#: **A lista de modelos NÃO vive aqui.** Ela está em
#: `gz_mcp/models/gz_areas.py`, na área `clinica` — descobri em
#: 30/08/2026 que eu havia criado uma segunda lista, com sobreposição
#: parcial. Duas fontes de verdade sobre quem pode o quê é exatamente
#: o defeito que esta auditoria vem apontando nos outros módulos.
#:
#: O que sobra aqui é o que a área não expressa: **quanto** cada modelo
#: pode. `gz_liberar` trata a área inteira com a mesma permissão, e a
#: clínica precisa de granularidade:
#:
#: - o sorteio pode ser criado, não alterado — mudá-lo depois de aberto
#:   invalida os números distribuídos, e isso não se explica ao
#:   ganhador;
#: - a UC não pode ser apagada — o histórico por competência pende
#:   dela, e removê-la levaria a série junto;
#: - o CID-10 é catálogo de referência: acrescentar sim, apagar não.
#:
#: Modelo não listado aqui recebe leitura e escrita plenas pela área.
RESTRICOES = {
    # modelo: (ler, criar, editar, excluir)
    #
    # Sorteio: criar sim, alterar não. Mudá-lo depois de aberto
    # invalida os números já distribuídos, e isso não se explica ao
    # ganhador.
    "gz.clinica.sorteio": (True, True, False, False),
    # UC e histórico: apagar não. A série por competência pende da UC,
    # e removê-la levaria junto os dados de ativos e inativos.
    "gz.clinica.uc": (True, True, True, False),
    "gz.clinica.uc.competencia": (True, True, True, False),
    # CID-10 é catálogo de referência internacional:
    # acrescentar o que faltar sim, apagar não — código
    # apagado levaria junto o diagnóstico de quem já o recebeu.
    "gz.clinica.cid10": (True, True, True, False),
    # Fechamento trava lançamento na competência. Reabrir por conversa
    # desfaria uma trava contábil sem ninguém registrar por quê.
    "gz.clinica.fechamento": (True, False, False, False),

    # ── 26/09/2026: o que ficou de fora na auditoria de cobertura ──────
    # Comunicado: redigir sim; apagar não (o que já foi enviado é
    # histórico do que a clínica disse às famílias).
    "gz.clinica.comunicado": (True, True, True, False),
    # SÓ LEITURA — mexem em dinheiro de muitas famílias de uma vez, ou
    # são rastro do que aconteceu. Aplicar reajuste ou gerar remessa é
    # decisão de tela, com conferência; o MCP consulta e explica.
    "gz.clinica.reajuste": (True, False, False, False),
    "gz.clinica.convenio.remessa": (True, False, False, False),
    "gz.clinica.convenio.remessa.linha": (True, False, False, False),
    "gz.clinica.vinculo.evento": (True, False, False, False),
    "gz.clinica.lista.espera": (True, False, False, False),
    "gz.clinica.pre.autorizacao": (True, False, False, False),
    "gz.clinica.solicitacao.cadastro": (True, False, False, False),
    "gz.clinica.frequencia": (True, False, False, False),
    "gz.clinica.indicacao": (True, False, False, False),
    "gz.clinica.resgate": (True, False, False, False),
    "gz.clinica.ponto.movimento": (True, False, False, False),
    "gz.clinica.sorteio.numero": (True, False, False, False),
    "gz.clinica.documento.revisao": (True, False, False, False),
    # Papéis definem QUEM FAZ O QUÊ na clínica: mudança de permissão é
    # decisão de tela, nunca de conversa.
    "gz.clinica.papel": (True, False, False, False),
    # Emissão rápida: faturamento do balcão — consulta, não escrita.
    "gz.emissao.registro": (True, False, False, False),
    "gz.emissao.pagamento": (True, False, False, False),
    "gz.emissao.link": (True, False, False, False),
}


#: Modelos da área `clinica` que precisam de ESCRITA.
#:
#: `gz_liberar` é chamado com `escrita=False` no `gz_mcp`, por
#: prudência. Estes são os de configuração pura, onde criar e editar
#: por conversa é o objetivo declarado:
#:
#: > "Ler, escrever, editar e excluir o que não é registro médico ou de
#: > paciente sensível. Mas pode incluir, excluir, editar, deletar
#: > exames, procedimentos, convênios... enfim, me ajudar com as
#: > configurações."
COM_ESCRITA = [
    "gz.clinica.exame.catalogo",
    "gz.clinica.exame.painel",
    "gz.clinica.procedimento",
    "gz.clinica.especialidade",
    "gz.clinica.tipo.consulta",
    "gz.clinica.consultorio",
    "gz.clinica.convenio.coparticipacao",
    "gz.clinica.convenio.beneficio",
    "gz.clinica.recompensa",
    "gz.clinica.referral.evento",
    "gz.clinica.parceiro.desconto",
    "gz.clinica.prescricao.template",
    "gz.clinica.prescricao.template.item",
    "gz.clinica.whatsapp.rule",
    "gz.clinica.profissional.disponibilidade",
    "gz.clinica.profissional.ausencia",
    "gz.clinica.substancia.alergenica",
    # 26/09/2026 — configuração que ficou de fora na auditoria:
    "gz.clinica.exame.painel.categoria",
    "gz.clinica.exame.subcategoria",
    "gz.clinica.plano.comercial",
    "gz.clinica.plano.prazo",
    "gz.clinica.cidade",
    "gz.recepcao.template",
]


class AiToolAccess(models.Model):
    _inherit = "ai.tool.access"


    @api.private
    @api.model
    def gz_clinica_cobertura(self):
        """O que os menus de Configurações têm e o MCP não alcança.

        **Fora do RPC** (`@api.private`, onda a5, AC8): lê os menus e a
        allowlist do MCP em `sudo`, e no Odoo 19 o `call_kw` não confere
        nada além do nome — o portal e qualquer interno liam por RPC o que o
        gateway pode em cada modelo. Quem chama é Python (teste de
        cobertura, conversa do administrador); nenhuma tela, JS, dado nem
        ferramenta do MCP usa o nome.

        **Nasceu de uma falha real.** Em 30/08/2026, cinco itens do
        menu Configurações estavam fora da allowlist — incluindo os
        painéis de exame criados no mesmo dia.

        Comparar menu com allowlist à mão é o tipo de conferência que
        se esquece de refazer. Este método faz a comparação, e pode ser
        chamado por conversa: "o MCP alcança tudo das configurações?".

        Devolve dicionário, não texto: quem consome é ferramenta e
        tela, e cada uma formata do seu jeito.
        """
        Menu = self.env["ir.ui.menu"].sudo()
        raiz = self.env.ref("gz_clinica.menu_configuracoes",
                            raise_if_not_found=False)
        if not raiz:
            return {"erro": "Menu de Configurações não encontrado."}

        cobertos, descobertos = [], []
        # TODOS os níveis (26/09/2026): as Configurações passaram a ter
        # seções, e os filhos diretos viraram as seções — sem ação. Com
        # "parent_id =" o método respondia "0 de 0", em silêncio.
        for menu in Menu.search([("id", "child_of", raiz.id),
                                 ("id", "!=", raiz.id)]):
            acao = menu.action
            if not acao or acao._name != "ir.actions.act_window":
                continue
            modelo = acao.res_model
            # `res.config.settings` é transitório e `ir.actions.report`
            # é técnico — nenhum dos dois se administra por allowlist.
            if modelo in ("res.config.settings", "ir.actions.report"):
                continue
            if not self.env[modelo]._auto:
                continue          # TransientModel: sem tabela
            acesso = self.sudo().search(
                [("model_id.model", "=", modelo)], limit=1)
            destino = cobertos if acesso else descobertos
            destino.append({
                "menu": menu.name,
                "modelo": modelo,
                "ler": acesso.allow_read if acesso else False,
                "criar": acesso.allow_create if acesso else False,
                "editar": acesso.allow_update if acesso else False,
                "excluir": acesso.allow_delete if acesso else False,
            })
        return {
            "cobertos": cobertos,
            "descobertos": descobertos,
            "total": len(cobertos) + len(descobertos),
            "resumo": ("%s de %s itens do menu Configurações estão "
                       "liberados ao MCP." % (len(cobertos),
                                              len(cobertos) + len(descobertos))),
        }

    @api.model
    def _gz_semear_clinica(self):
        """Cria os acessos que faltam, sem tocar nos que existem.

        Chamado pelo `post_init_hook`. Idempotente de propósito:
        reinstalar o módulo não deve reverter permissão que o
        administrador ajustou depois.
        """
        Modelo = self.env["ir.model"].sudo()
        criados, existentes, ausentes = [], [], []

        for nome in COM_ESCRITA + list(RESTRICOES):
            ler, criar, editar, excluir = RESTRICOES.get(
                nome, (True, True, True, True))
            modelo = Modelo.search([("model", "=", nome)], limit=1)
            if not modelo:
                # Modelo pode não existir se a clínica for instalada
                # parcialmente, ou se o WhatsApp não estiver instalado.
                # Registra e segue — abortar a instalação por causa de
                # um catálogo seria desproporcional.
                ausentes.append(nome)
                continue
            acesso = self.sudo().search(
                [("model_id", "=", modelo.id)], limit=1)
            if acesso:
                # **O que existe manda.** Se o administrador restringiu
                # um modelo, sobrescrever desfaria a decisão dele sem
                # aviso — e ele descobriria quando o MCP escrevesse
                # onde não devia.
                existentes.append(nome)
                continue
            self.sudo().create({
                "model_id": modelo.id,
                "allow_read": ler,
                "allow_create": criar,
                "allow_update": editar,
                "allow_delete": excluir,
            })
            criados.append(nome)

        _logger.info(
            "GZ MCP clínica: %s acesso(s) criado(s), %s já existiam.",
            len(criados), len(existentes))
        if existentes:
            _logger.info(
                "GZ MCP clínica: mantidos como estavam — %s. A "
                "configuração de quem administra prevalece.",
                ", ".join(existentes))
        if ausentes:
            _logger.warning(
                "GZ MCP clínica: modelo(s) não encontrado(s) — %s.",
                ", ".join(ausentes))
        return True
