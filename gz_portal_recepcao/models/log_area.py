# -*- coding: utf-8 -*-
"""O registro de acessos da Gestão de Contratos (parecer 07 §10.4; guia §3, itens 5 e 9).

Uma linha por fato que importa para saber "quem viu o quê": entrar numa unidade, buscar (SEM o texto
buscado), abrir um pedido, ver uma foto (qual), abrir o histórico, recusa (404) e limite (429), sair
e sessão fechada por falta de uso. Guarda o nome e o login DE ENTÃO (texto: se alguém renomear o
contato, a trilha continua dizendo quem foi) e, na personificação do administrador
(`gz_addons`, `/gz/impersonate`), o usuário real.

**Imutável** no modelo (a ACL não alcança o administrador): `write` sempre recusa; `unlink` só pelo
expurgo da rotina, com a marca do servidor e só o vencido (12 meses; recusa e limite, 30 dias). O
padrão é o de `gz.termo.link.log` (`gz_contratos_clinica/models/termo_link.py`). Quem lê: o gestor
(as unidades dele) e o administrador, no Odoo; a recepcionista não lê registro nenhum.
"""
import logging
from datetime import timedelta

from odoo import api, fields, models
from odoo.exceptions import UserError
from odoo.http import request

from odoo.addons.gz_clinica.models.gz_marcas import MARCA, gz_marca

_logger = logging.getLogger(__name__)

ATOS = [
    ("unidade", "Entrou na unidade"),
    ("buscou", "Buscou"),
    ("abriu_pedido", "Abriu o pedido"),
    ("viu_foto", "Viu uma foto"),
    ("viu_notas", "Abriu o histórico e notas"),
    ("negado", "Recusado"),
    ("limite", "Acima do limite"),
    ("saiu", "Saiu"),
    ("expirou", "Sessão fechada sem uso"),
    # R2 (FR2): os atos que gravam (cada um também no chatter do pedido, pelas funções de sempre)
    ("aprovou", "Aprovou"),
    ("pediu_foto", "Pediu uma foto nova"),
    ("nao_aprovou", "Não aprovou"),
    ("nao_fui_eu", "Bloqueou (\"Não fui eu\")"),
    ("reenviou", "Reenviou o link"),
    ("liberou_codigo", "Liberou novo código ao associado"),
    # 2611a: o que barrava o Aprovar, resolvido na ficha
    ("tirou_do_pedido", "Tirou alguém do pedido (Conferir na recepção)"),
    ("usou_cadastro", "Ligou o cadastro existente à família (conferiu o documento)"),
    ("confirmou_troca", "Confirmou a troca de celular do titular (conferiu o documento)"),
    ("capturou", "Capturou foto no balcão"),
    ("ligou", "Registrou uma ligação"),
    ("viu_telefone", "Viu o telefone para ligar"),
    ("anotou", "Escreveu uma nota"),
    ("whatsapp", "Abriu o WhatsApp"),
    ("baixou_contrato", "Baixou o contrato (PDF)"),
    ("contrato_novo", "Contrato de Dependentes enviado"),
    ("viu_relatorio", "Viu o relatório de inclusão"),
    ("exportou_relatorio", "Exportou o relatório de inclusão"),
    # R3 (FR3)
    ("contrato_negado", "Contrato de Dependentes recusado"),
    ("corrigiu", "Corrigiu o pedido (termo novo)"),
    ("devolveu", "Devolveu ao associado para corrigir"),
    ("editou_contrato", "Editar contrato enviado (aditivo ou inclusão)"),
    ("abriu_editar", "Abriu o Editar contrato"),
    # R4 (FR4)
    ("registrou_cancelamento", "Registrou um pedido de desistência ou cancelamento"),
    ("avisou_cooperativa", "Respondeu \"Sim\" ao \"Já enviou?\" do lembrete da cooperativa"),
    # correção 1 da obra 0512 (REV-1): a divergência da remessa resolvida no balcão
    ("resolveu_divergencia", "Marcou como resolvida uma divergência da remessa da cooperativa"),
    # FR6
    ("exportou_pacote", "Exportou o pacote para o convênio (relatório + contratos)"),
    # FR9: a assinatura em papel (offline)
    ("contrato_papel", "Contrato de Dependentes salvo para assinatura em papel"),
    ("imprimiu_termo_papel", "Imprimiu o termo para assinatura em papel"),
    ("anexou_termo_papel", "Anexou o termo assinado em papel"),
    # FR8: a aba Auditoria (envio e autorização da cooperativa)
    ("viu_auditoria", "Abriu a aba Auditoria"),
    ("autorizou_coop", "Marcou \"Autorizado pela cooperativa\""),
    # FR11: a impressão da lista da Auditoria (o "autorizou_coop" acima fica só para o histórico)
    ("imprimiu_auditoria", "Imprimiu a lista da Auditoria (enviados no período)"),
    # FR12: o "Upload da …" da ficha (a foto anterior fica anexada no histórico do pedido)
    ("substituiu_foto", "Substituiu uma foto do pedido (upload na ficha)"),
    # FR13: a pergunta de segunda-feira (detalhe: sim / nao / nao_havia)
    ("respondeu_envio", "Respondeu se enviou o relatório à cooperativa"),
    # FR14: exclusão de dependente ou cancelamento pela recepção
    ("saida_salvou", "Gerou termo de exclusão ou cancelamento"),
    ("saida_imprimiu", "Imprimiu termo de exclusão ou cancelamento"),
    ("saida_anexou", "Anexou termo de exclusão ou cancelamento assinado (a saída foi feita)"),
    ("saida_descartou", "Descartou termo de exclusão ou cancelamento"),
    ("saida_cooperativa", "Respondeu \"Sim\" ao \"Já enviou?\" do lembrete da cooperativa "
                          "(exclusão ou cancelamento)"),
    ("mudou_saida_eletronica", "Mudou a assinatura eletrônica dos termos de exclusão e "
                               "cancelamento"),
    # C9/D8 (O2E): a chave da UNIDADE para o termo de exclusão pedido no portal ir ao celular
    ("mudou_portal_exclusao_eletronica", "Mudou a assinatura no celular da exclusão pedida no "
                                         "portal"),
    # obra 0811 (R-SEG). Item 1: a UC digitada no Aprovar que não confere. V3 (dono, 09/11 18:18):
    # a redigitação saiu (a UC é Confere/Não); os dois valores ficam só para ler o registro antigo
    ("uc_nao_confere", "Digitou a UC errada ao aprovar (conferência)"),
    # ... e a 5ª em 24 h PARA o Aprovar do pedido por 24 h (o gestor é avisado: uma vez por parada)
    ("uc_parou", "Aprovar travado: UC errada 5 vezes em 24 h"),
    # REL (item 2: baixar ≠ enviar; item 4: o CEP no servidor)
    ("confirmou_envio", "Marcou o relatório como enviado ao convênio (por declaração)"),
    ("desfez_envio", "Desfez o \"Sim\" do \"Já enviou?\" do relatório"),
    ("buscou_cep", "Buscou o endereço pelo CEP"),
    # obra 0811 (R-SEG parte 2): o "Atualizar contato" (o número da troca no detalhe; nunca o
    # contato nem o código) e o "Número errado" desfeito
    ("contato_codigo", "Atualizar contato: código enviado ao contato novo"),
    ("contato_trocou", "Atualizou o contato (confirmado no aparelho da pessoa)"),
    ("contato_negado", "Atualizar contato recusado"),
    ("desfez_numero_errado", "Desfez o \"Número errado\""),
    # revisão da parte 2 (I1): abrir a gaveta mostra o contato completo do titular
    ("abriu_contato", "Abriu o Atualizar contato (celular e e-mail completos)"),
]
#: o que prova acesso: 12 meses; recusa e limite: 30 dias
RETENCAO_DIAS = 365
RETENCAO_CURTA_DIAS = 30
#: REL (ENG-REL §3.6): a busca do CEP é ato de uso, sem valor de prova — 30 dias (minimização)
ATOS_CURTOS = ("negado", "limite", "buscou_cep")
#: a chave de sessão do `gz_addons` com o usuário real da personificação
CHAVE_PERSONIFICACAO = "gz_imp_uid"
MARCA_EXPURGO = "gz_rc_expurgo"


class GzRecepcaoLog(models.Model):
    _name = "gz.recepcao.log"
    _description = "Gestão de Contratos: registro de acessos"
    _order = "data desc, id desc"
    _rec_name = "ato"

    data = fields.Datetime("Quando", required=True, readonly=True, index=True,
                           default=fields.Datetime.now)
    usuario_id = fields.Many2one("res.users", "Usuário", readonly=True, index=True,
                                 ondelete="restrict")
    usuario_nome = fields.Char("Nome (na hora)", readonly=True)
    usuario_login = fields.Char("Login (na hora)", readonly=True)
    uid_real_id = fields.Many2one(
        "res.users", "Personificado por", readonly=True, ondelete="restrict",
        help="Quando o administrador estava personificando a recepcionista: quem ele é.")
    empresa_id = fields.Many2one("res.company", "Unidade", readonly=True, index=True)
    ato = fields.Selection(ATOS, "O que fez", required=True, readonly=True, index=True)
    pedido_id = fields.Many2one("gz.clinica.adesao", "Pedido", readonly=True, index=True,
                                ondelete="set null")
    referencia = fields.Char("Referência", readonly=True,
                             help="O número do pedido em texto (fica mesmo se o pedido sair).")
    campo = fields.Char("Detalhe", readonly=True,
                        help="Qual foto foi vista (conta de luz, documento, verso, selfie); no R2, o "
                             "detalhe do ato (o motivo M1–M5, o resultado da ligação, o convênio e "
                             "o período do relatório). Nunca texto digitado pela recepcionista.")
    ip = fields.Char("IP", readonly=True)
    navegador = fields.Char("Navegador", readonly=True)

    def write(self, vals):
        raise UserError(self.env._("O registro de acessos da Gestão de Contratos não se altera."))

    @api.ondelete(at_uninstall=False)
    def _gz_so_o_expurgo(self):
        """Só a rotina apaga, e só o vencido (o guia manda desligar pela chave da unidade, nunca
        desinstalar: a desinstalação apagaria a tabela inteira)."""
        if not gz_marca(self.env, MARCA_EXPURGO):
            raise UserError(self.env._(
                "O registro de acessos da Gestão de Contratos não se apaga à mão."))
        agora = fields.Datetime.now()
        for linha in self:
            dias = RETENCAO_CURTA_DIAS if linha.ato in ATOS_CURTOS else RETENCAO_DIAS
            if linha.data > agora - timedelta(days=dias):
                raise UserError(self.env._("Linha do registro ainda no prazo de guarda."))

    # ── gravar ──────────────────────────────────────────────────────────
    @api.model
    def _gz_registrar(self, ato, empresa=None, pedido=None, campo=None):
        """Grava UM fato (em `sudo`; quem chama já passou pela porta). Nunca o texto buscado, o CPF
        nem o arquivo."""
        usuario = self.env.user
        valores = {
            "ato": ato,
            "usuario_id": usuario.id,
            "usuario_nome": (usuario.sudo().name or "")[:120],
            "usuario_login": (usuario.sudo().login or "")[:120],
            "empresa_id": empresa.id if empresa else False,
            "pedido_id": pedido.id if pedido else False,
            "referencia": (pedido.sudo().name or "")[:64] if pedido else False,
            "campo": campo or False,
        }
        if request:
            pedido_http = request.httprequest
            valores["ip"] = (pedido_http.remote_addr or "")[:64]
            valores["navegador"] = (pedido_http.headers.get("User-Agent") or "")[:200]
            real = request.session.get(CHAVE_PERSONIFICACAO)
            if isinstance(real, int) and real != usuario.id:
                valores["uid_real_id"] = self.env["res.users"].sudo().browse(real).exists().id
        return self.sudo().create(valores)

    @api.model
    def _gz_contar(self, ato, horas=1):
        """Quantas vezes o usuário atual fez `ato` na última `horas` (o teto por hora)."""
        desde = fields.Datetime.now() - timedelta(hours=horas)
        return self.sudo().search_count([("usuario_id", "=", self.env.uid), ("ato", "=", ato),
                                         ("data", ">=", desde)])

    @api.model
    def _gz_ultimo_acesso(self, empresa):
        """Quando o usuário atual fez algo na unidade pela última vez (a base do "NOVO")."""
        linha = self.sudo().search([("usuario_id", "=", self.env.uid),
                                    ("empresa_id", "=", empresa.id),
                                    ("ato", "not in", ATOS_CURTOS)],
                                   order="data desc, id desc", limit=1)
        return linha.data

    # ── a rotina de retenção ───────────────────────────────────────────
    @api.model
    def _cron_expurgar(self):
        agora = fields.Datetime.now()
        vencidas = self.sudo().search([
            "|", "&", ("ato", "in", ATOS_CURTOS),
            ("data", "<", agora - timedelta(days=RETENCAO_CURTA_DIAS)),
            "&", ("ato", "not in", ATOS_CURTOS),
            ("data", "<", agora - timedelta(days=RETENCAO_DIAS))], limit=5000)
        vencidas.with_context(**{MARCA_EXPURGO: MARCA}).unlink()
        # R2: os códigos de ato (só servem contra o duplo clique e a repetição da rede)
        self.env["gz.recepcao.ato"].sudo()._gz_expurgar()
        return len(vencidas)
