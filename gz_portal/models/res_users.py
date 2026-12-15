# -*- coding: utf-8 -*-
"""O contexto da casca do portal, disponível a partir de qualquer tela.

**Por que isto saiu do controller.** A casca precisa saber quem é o
associado, quais seções existem, qual delas está ativa e quantos itens
esperam por ele. No controller do `gz_portal` isso funciona — mas seis
telas do `gz_clinica` (agendar, detalhe, reagendar, dependentes,
voucher) e as do próprio Odoo (`/my/invoices`) NÃO passam por ele.

Elas passam todas pelo `portal.portal_layout`, que o `gz_portal` herda
para envolvê-las na casca. E um template não pode chamar um método de
controller — só de modelo.

Pôr aqui foi o que permitiu integrar as seis telas sem reescrever
nenhuma: a moldura muda, o miolo continua o do `gz_clinica`. Duas
implementações da mesma tela divergiriam na primeira alteração, e a
versão bonita passaria a mostrar regra velha.
"""
import logging
from datetime import timedelta

from odoo import api, fields, models

_logger = logging.getLogger(__name__)

#: As seções da lateral, na ordem em que aparecem.
#:
#: `rota` é o que o item aponta; `chave` é o que marca o item ativo;
#: `grupo` é o rótulo acima. `externo` abre em outra aba e não é rota
#: nossa — item que tira a pessoa do site tem que dizer isso antes.
SECOES = [
    {"chave": "inicio", "rota": "/my", "rotulo": "Início",
     "icone": "fa-home", "grupo": "Atendimento"},
    {"chave": "consultas", "rota": "/my/consultas", "rotulo": "Consultas",
     "icone": "fa-calendar"},
    {"chave": "documentos", "rota": "/my/documentos", "rotulo": "Documentos",
     "icone": "fa-file-text-o"},
    {"chave": "saude", "rota": "/my/saude", "rotulo": "Minhas medidas",
     "icone": "fa-heartbeat"},
    {"chave": "tratamentos", "rota": "/my/tratamentos",
     "rotulo": "Tratamentos", "icone": "fa-list-alt"},
    {"chave": "plano", "rota": "/my/plano", "rotulo": "Meu plano",
     "icone": "fa-id-card-o", "grupo": "Associado"},
    {"chave": "financeiro", "rota": "/my/financeiro", "rotulo": "Financeiro",
     "icone": "fa-file-text"},
    {"chave": "descontos", "rota": "/my/descontos", "rotulo": "Descontos",
     "icone": "fa-tag"},
    {"chave": "indicacoes", "rota": "/my/pontos", "rotulo": "Indicações",
     "icone": "fa-users"},
    {"chave": "suporte", "rota": "/my/suporte", "rotulo": "Suporte",
     "icone": "fa-life-ring", "grupo": "Ajuda"},
    {"chave": "avaliacao", "rota": None, "rotulo": "Avaliação",
     "icone": "fa-star-o", "externo": True},
]

#: Qual seção a lateral marca como ativa, para cada caminho que NÃO é
#: rota do gz_portal. Sem isto, quem entra em `/my/agendar` vê a lateral
#: sem nada aceso e perde a referência de onde está.
#:
#: Prefixo, e não igualdade: `/my/consulta/42/reagendar` é Consultas.
SECAO_POR_PREFIXO = [
    ("/my/agendar", "consultas"),
    ("/my/consulta", "consultas"),
    ("/my/documento", "documentos"),
    ("/my/saude", "saude"),
    ("/my/tratamentos", "tratamentos"),
    ("/my/invoices", "financeiro"),
    ("/my/pontos", "indicacoes"),
    ("/my/voucher", "indicacoes"),
    ("/my/dependentes", "perfil"),
    ("/my/dados", "perfil"),
]


class ResUsers(models.Model):
    _inherit = "res.users"

    @api.model
    def gz_portal_contexto(self, caminho=None):
        """Tudo que a casca precisa, para qualquer tela do portal.

        Chamado do QWeb — por isso devolve um dicionário simples, e não
        recordsets soltos que o template teria que destrinchar.

        Falha SEM derrubar a página: um erro aqui apareceria como 500 em
        cima de uma tela que funcionava antes de o portal existir
        (`/my/invoices`, por exemplo). Devolve o mínimo e registra.
        """
        try:
            return self._gz_portal_contexto(caminho)
        except Exception:  # noqa: BLE001
            _logger.exception(
                "gz_portal: falha ao montar o contexto da casca para %s. "
                "A página é servida sem lateral.", caminho)
            return {"gz_falhou": True, "secoes": [], "contadores": {},
                    "secao": "", "parceiro": self.env.user.partner_id,
                    "unidade": self.env.company, "empresa": self.env.company,
                    "iniciais": "?", "url_avaliacao": ""}

    def _gz_portal_contexto(self, caminho=None):
        parceiro = self.env.user.partner_id
        icp = self.env["ir.config_parameter"].sudo()
        return {
            "secao": self._gz_secao_do_caminho(caminho),
            "secoes": SECOES,
            "parceiro": parceiro,
            "unidade": self._gz_unidade(parceiro),
            "empresa": self.env.company,
            # **A cidade vem PRONTA, não pelo `partner_id`.**
            #
            # O template lia `unidade.partner_id.city`, e o usuário
            # portal não tem permissão de ler `res.partner` da empresa
            # — a record rule nativa barra, e a página inteira responde
            # 403.
            #
            # Descoberto ao rodar a suíte em 30/08/2026: TODAS as doze
            # rotas do portal falhavam. Nunca apareceu em uso porque
            # quem testa manualmente está logado como interno.
            "unidade_cidade": self._gz_cidade_da_unidade(),
            "contadores": self._gz_contadores(parceiro),
            "iniciais": self._gz_iniciais(parceiro.name),
            "url_avaliacao": icp.get_param("gz_portal.url_avaliacao", ""),
            "whatsapp_recepcao": icp.get_param("gz_portal.whatsapp_recepcao", ""),
            "telefone_recepcao": icp.get_param("gz_portal.telefone_recepcao", ""),
            "horario_atendimento": icp.get_param(
                "gz_portal.horario_atendimento", "Seg a sex, 7h30 às 18h"),
            "gz_falhou": False,
        }


    @api.model
    def _gz_cidade_da_unidade(self):
        """A cidade da unidade, lida com privilégio.

        `sudo()` restrito a UM campo de UM registro: a empresa ativa.
        Não é buraco — é o mínimo para a casca mostrar onde o associado
        se atende.
        """
        empresa = self.env.company
        if not empresa:
            return ""
        return empresa.sudo().partner_id.city or ""

    @api.model
    def _gz_secao_do_caminho(self, caminho):
        """Qual item da lateral acende, a partir da URL.

        O prefixo mais LONGO vence: `/my/documentos` (seção própria) não
        pode ser capturado por `/my/documento` (o download). Ordenar por
        tamanho evita depender da ordem em que a lista foi escrita.
        """
        caminho = (caminho or "").rstrip("/") or "/my"
        if caminho in ("/my", "/my/home"):
            return "inicio"
        for secao in SECOES:
            if secao.get("rota") and caminho == secao["rota"]:
                return secao["chave"]
        for prefixo, chave in sorted(SECAO_POR_PREFIXO,
                                     key=lambda p: -len(p[0])):
            if caminho.startswith(prefixo):
                return chave
        return ""

    @api.model
    def _gz_iniciais(self, nome):
        partes = [p for p in (nome or "").split() if p]
        if not partes:
            return "?"
        return (partes[0][0] + (partes[-1][0] if len(partes) > 1 else "")).upper()

    @api.model
    def _gz_ids_familia(self, parceiro):
        return [parceiro.id] + parceiro.gz_dependente_ids.ids

    @api.model
    def _gz_unidade(self, parceiro):
        """A unidade da próxima consulta, ou a da sessão.

        Se o associado tem consulta marcada em outra unidade, é ELA que
        a lateral mostra — o endereço precisa ser o do lugar aonde ele
        vai, não o do lugar de onde ele costuma ser.
        """
        Consulta = self.env.get("gz.clinica.consulta")
        if Consulta is None:
            return self.env.company
        proxima = Consulta.sudo().search([
            ("paciente_id", "in", self._gz_ids_familia(parceiro)),
            ("estado", "in", ("agendada", "sala_espera")),
            ("data_hora", ">=", fields.Datetime.now() - timedelta(hours=2)),
        ], order="data_hora asc", limit=1)
        return proxima.company_id if proxima and proxima.company_id \
            else self.env.company

    @api.model
    def _gz_contadores(self, parceiro):
        """Bolhas da lateral: só onde há ação represada.

        Se toda seção tivesse número, nenhum significaria nada — o
        vermelho perde efeito quando vira decoração.
        """
        Move = self.env.get("account.move")
        if Move is None:
            return {}
        hoje = fields.Date.context_today(self.env.user)
        vencidas = Move.sudo().search_count([
            ("partner_id", "in", self._gz_ids_familia(parceiro)),
            ("move_type", "=", "out_invoice"),
            ("state", "=", "posted"),
            ("payment_state", "in", ("not_paid", "partial")),
            ("invoice_date_due", "<", hoje),
        ])
        return {"financeiro": vencidas} if vencidas else {}
