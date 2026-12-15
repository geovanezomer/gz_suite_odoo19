# -*- coding: utf-8 -*-
"""E3 do motor de família (obra ARQ, F3, etapa 2; `05_desenho_motor.md` §3 "Efeito do termo",
REV-2): a PONTE dos termos.

* **O efeito do termo assinado passa pelo motor.** O termo da família (excluir, sair pelo próprio,
  virar titular, incluir) assinado chama `gz.clinica.familia.efetivar(acao, vínculo,
  Ator.termo(termo), dados, SEM_PREVIA, chave="termo:<termo>:<vínculo>")` — o adaptador único
  `_gz_motor_efeito_do_termo`. A recusa do motor (`ok=False`) vira `UserError` com o texto dela:
  o `_gz_aplicar_efeito` marca "falhou" e cria a tarefa (REV-2), nunca "executado". O termo
  assinado duas vezes faz o efeito uma vez (a chave).
* **Que ação o termo faz.** A gravada pelo motor quando gerou o termo (`gz_motor_acao`); os termos
  em voo (gerados antes da ponte) dizem pela ponte que os gerou (`_gz_motor_acao_do_termo`,
  despacho: a Gestão de Contratos lê as marcas dela). Todo termo de INCLUSÃO assinado passa pelo
  motor ("incluir": a entrada é na aprovação; o termo confere que ainda vale). O termo de EXCLUSÃO
  sem ação (o automático, gerado DEPOIS da saída) só registra, como sempre.
* **Quem o motor deixa o termo autorizar** (`_gz_motor_termo_autoriza`): só o termo assinado e
  ainda sem efeito, e só sobre a família dele.
* **O termo para assinar** (`_gz_motor_gerar_termo`): sair pelo próprio e virar titular (assinados
  pelo dependente) e a saída pedida pelo titular (`_gz_pedir_saida_por_termo`, ARQ-Q57) nascem
  aqui quando a Gestão de Contratos não está instalada — nunca mais "o módulo dos termos não está
  instalado" com este módulo instalado.
"""
from markupsafe import Markup

from odoo import _, api, fields, models
from odoo.exceptions import UserError

from odoo.addons.gz_base.models.gz_extensao import gz_despacho
from odoo.addons.gz_clinica.models.familia_ator import Ator
from odoo.addons.gz_clinica.models.familia_frases import frase_multa
from odoo.addons.gz_clinica.models.familia_motor import SEM_PREVIA
from odoo.addons.gz_clinica.models.gz_marcas import MARCA
from odoo.addons.gz_contratos.models.contrato import GzDados

from .contrato_clinica import _moeda

#: as ações da família que um termo assinado faz (o código do CATÁLOGO do motor)
ACOES_DO_TERMO = [
    ("excluir", "Tirar do contrato (o titular assina)"),
    ("sair_proprio", "Sair do convênio (o dependente assina)"),
    ("virar_titular", "Sair para ter o próprio contrato (o dependente assina)"),
    ("incluir", "Incluir dependente (o titular assina)"),
    # E5 (decisão R3 do coordenador): o termo de cancelamento do balcão, assinado, cancela pelo motor
    ("cancelar", "Cancelar o contrato (o titular assina)"),
]
#: as ações assinadas pelo próprio dependente (o termo de exclusão em nome dele, Q49/Q54)
ASSINA_O_DEPENDENTE = ("sair_proprio", "virar_titular")
CAMPOS_DO_MOTOR = ("gz_motor_acao", "gz_motor_motivo", "gz_motor_troca_ids", "gz_motor_isencao",
                   "gz_motor_pedido_em")


class GzContratoMotorFamilia(models.Model):
    _inherit = "gz.contrato"

    gz_motor_acao = fields.Selection(
        ACOES_DO_TERMO, "Ação da família", readonly=True, copy=False,
        help="O que este termo faz na família ao ser assinado, pelo motor de família (gravado "
             "pelo sistema ao gerar o termo).")
    gz_motor_motivo = fields.Char("Motivo da ação", readonly=True, copy=False)
    gz_motor_isencao = fields.Char(
        "Isenção da multa (gestor)", readonly=True, copy=False,
        help="Q-C (dono, 15/12): o gestor isentou a multa própria de quem este termo tira, com o "
             "motivo (e quem isentou). Gravado só pelo sistema; vai ao histórico da saída.")
    # Decisão 6 do dono (15/12, F3 etapa 3c): a multa do termo de saída é a do dia do PEDIDO
    gz_motor_pedido_em = fields.Datetime(
        "Pedido em", readonly=True, copy=False,
        help="Quando a saída foi pedida (o termo gerado pelo motor). A multa de quem sai é a "
             "deste dia, assinado quando for. Gravado só pelo sistema; sem ele (termo antigo), "
             "vale a data de criação do termo.")
    # REAUD-2 (C3; decisão do dono de 15/12): a troca é POR PESSOA — cada entrada do mesmo pedido
    # isenta UMA saída, a de maior multa (`_gz_pares_da_troca`); era um "sim/não" do termo inteiro
    gz_motor_troca_ids = fields.Many2many(
        "gz.clinica.paciente.convenio", "gz_contrato_motor_troca_rel", "contrato_id",
        "vinculo_id", string="Saem em troca", readonly=True, copy=False,
        help="S2d/S2e: quem este termo de exclusão tira EM PAR com quem entra no mesmo pedido "
             "(cada entrada, uma saída — a de maior multa): sem a multa própria, e quem entra "
             "fica com o tempo que faltava. Se a entrada não acontecer, a multa é cobrada. "
             "Gravado só pelo sistema.")

    def _gz_motor_so_do_servidor(self, vals_list):
        if not self.env.su and any(set(CAMPOS_DO_MOTOR) & set(vals) for vals in vals_list):
            raise UserError(_("O que o termo faz na família é gravado só pelo sistema."))

    @api.model_create_multi
    def create(self, vals_list):
        self._gz_motor_so_do_servidor(vals_list)
        return super().create(vals_list)

    def write(self, vals):
        self._gz_motor_so_do_servidor([vals])
        return super().write(vals)

    # ── que ação, sobre quem, com que dados ──────────────────────────────────────────────────
    @gz_despacho
    def _gz_motor_acao_do_termo(self):
        """A ação da família deste termo assinado: a que o motor gravou; todo termo de inclusão é
        "incluir". Os termos em voo da Gestão de Contratos respondem pela ponte dela. "" = este
        termo não muda a família (só registra)."""
        self.ensure_one()
        termo = self.sudo()
        if termo.gz_motor_acao:
            return termo.gz_motor_acao
        if termo.efeito != "inclusao":
            return ""
        # BUG-4 (C2): o termo de inclusão em voo de uma família já encerrada (o titular inativo e
        # sem aguardar a aprovação) só registra, como antes da ponte — sem "efeito pendente" falso
        titular = termo.vinculo_id
        if titular and not (titular.ativo or titular.aguardando_aprovacao):
            return ""
        return "incluir"

    @gz_despacho
    def _gz_motor_motivo_do_termo(self):
        """O motivo livre da ação (o que quem pediu escreveu), ou ""."""
        self.ensure_one()
        return self.sudo().gz_motor_motivo or ""

    @gz_despacho
    def _gz_motor_dados_do_termo(self, acao):
        """Os `dados` da ação do motor para este termo assinado. Saídas: o motivo do histórico e a
        troca no mesmo termo (S2d). O dono de outro termo (o cancelamento do balcão) acrescenta os
        dele (a data do pedido, a isenção conferida)."""
        self.ensure_one()
        if acao == "incluir":
            return {"vinculo_ids": self.sudo().dependente_vinculo_ids.ids}
        dados = {"motivo": self._gz_motor_texto_do_termo(acao)}
        if self.sudo().gz_motor_troca_ids:
            dados["troca_ids"] = self.sudo().gz_motor_troca_ids.ids
        if acao == "excluir" and self.sudo().gz_motor_isencao:
            dados["isentar"] = self.sudo().gz_motor_isencao
        pedido_em = self.sudo().gz_motor_pedido_em or self.sudo().create_date
        if acao == "excluir" and pedido_em:
            # decisão 6 do dono (15/12, F3 etapa 3c): a multa é a do dia do PEDIDO — a geração
            # deste termo —, não a do dia da assinatura (o motor converte ao dia da unidade)
            dados["pedido_em"] = fields.Datetime.to_string(pedido_em)
        return dados

    # ── REAUD-1 (C3; decisão do dono de 15/12): o termo de exclusão diz a multa ──────────────
    def _gz_motor_multa_do_termo(self):
        """A multa de quem este termo de EXCLUSÃO ("excluir", o titular assina) tira — a regra
        única do motor (`gz.clinica.familia._gz_multa_da_saida`: a prévia, o termo e o efeito dão
        o mesmo valor), com a troca e a isenção gravadas no termo. Outro termo: None."""
        self.ensure_one()
        termo = self.sudo()
        if termo.efeito != "exclusao" or termo._gz_motor_acao_do_termo() != "excluir":
            return None
        saem = termo.dependente_vinculo_ids.filtered("ativo")
        return self.env["gz.clinica.familia"].sudo()._gz_multa_da_saida(
            saem, None, termo._gz_motor_dados_do_termo("excluir"))

    def _gz_dados(self):
        dados = super()._gz_dados()
        multa = self._gz_motor_multa_do_termo()
        if multa is not None:
            dados["multa"] = GzDados("multa", {"valor": _moeda(multa["valor"]),
                                               "meses_restantes": multa["meses"]})
        return dados

    def _gz_renderizar(self, html):
        """REAUD-1 (C3): o termo de exclusão com multa (ou com a isenção do gestor) diz isso por
        escrito, no fim do texto — quem assina vê o valor que vai ser cobrado (o texto do modelo
        não muda; os anexos, também renderizados aqui, não levam o parágrafo)."""
        corpo = super()._gz_renderizar(html)
        termo = self.sudo()
        if not (html and termo.versao_id and html == termo.versao_id.corpo):
            return corpo
        multa = self._gz_motor_multa_do_termo()
        if multa and (multa["valor"] or multa["isenta"]):
            corpo = Markup(corpo) + Markup("<p>%s</p>") % frase_multa(multa)
        return corpo

    def _gz_motor_texto_do_termo(self, acao):
        """O motivo que vai no histórico da saída — o texto único (era repetido nas extensões da
        Gestão de Contratos)."""
        termo = self.sudo()
        if acao in ASSINA_O_DEPENDENTE:
            return _("Termo de exclusão %s assinado pelo próprio dependente.") % termo.name
        motivo = self._gz_motor_motivo_do_termo()
        if motivo:
            return _("Termo de exclusão %(t)s assinado pelo titular (%(m)s)") % {
                "t": termo.name, "m": motivo}
        return _("Termo de exclusão %s assinado pelo titular") % termo.name

    def _gz_motor_efeito_do_termo(self):
        """O adaptador único (REV-2): o efeito deste termo assinado, pelo motor, para cada
        vínculo que ele toca. A recusa vira `UserError` (o efeito "falhou" + tarefa). Devolve os
        resultados do motor ([] quando o termo não muda a família)."""
        self.ensure_one()
        acao = self._gz_motor_acao_do_termo()
        if not acao:
            return []
        termo = self.sudo()
        Familia = self.env["gz.clinica.familia"].sudo()
        ator = Ator.termo(termo)
        dados = self._gz_motor_dados_do_termo(acao)
        if acao in ("incluir", "cancelar"):
            alvos = termo.vinculo_id
        else:
            # só quem ainda está: quem já saiu (o termo reexecutado) não sai de novo
            alvos = termo.dependente_vinculo_ids.filtered("ativo")
        resultados = []
        for vinculo in alvos:
            # BUG-1 (C2): a chave do termo é o motor que faz, do próprio termo
            resultado = Familia.efetivar(acao, vinculo, ator, dados=dados, versao=SEM_PREVIA)
            if not resultado["ok"]:
                raise UserError((resultado["recusa"] or {}).get("texto")
                                or _("O efeito do termo não pôde ser aplicado."))
            resultados.append(resultado)
        return resultados


class GzClinicaFamiliaTermos(models.AbstractModel):
    """O motor de família com os termos: quem o termo autoriza e o termo para assinar."""
    _inherit = "gz.clinica.familia"

    @gz_despacho
    def _gz_motor_termo_autoriza(self, contrato, vinculo, acao=None):
        """O termo `contrato` faz efeito sobre `vinculo`: assinado, ainda sem efeito executado, e
        o vínculo é o titular do termo ou um dependente dele DESTA família (o dependente que mudou
        de família depois do termo não é mais tocado por ele)."""
        termo = contrato.sudo()
        if termo._name != "gz.contrato" or termo.estado != "assinado" \
                or termo.efeito_estado == "executado":
            return False
        # BUG-5 (C2): só a ação deste termo (o termo de exclusão não cancela o contrato)
        if acao and acao != termo._gz_motor_acao_do_termo():
            return False
        titular = termo.vinculo_id
        v = vinculo.sudo()
        if v == titular:
            return True
        return v in termo.dependente_vinculo_ids and v.titular_id == titular.paciente_id \
            and v.convenio_id == titular.convenio_id

    @gz_despacho
    def _gz_motor_termo_gerado(self, termos, acao, dados):
        """Q-C (C2): a isenção do gestor fica NO termo (o motivo e quem): assinado, a saída sai sem
        a multa própria e o histórico diz por quê. Decisão 6 (3c): o momento do pedido também."""
        if acao == "excluir":
            # decisão 6 (3c): o momento do pedido (o relógio do servidor, o mesmo da prévia)
            termos.sudo().write({"gz_motor_pedido_em": fields.Datetime.now()})
        motivo = " ".join(str(dados.get("isentar") or "").split())
        if acao == "excluir" and motivo:
            termos.sudo().write({"gz_motor_isencao": ("%s — %s" % (
                motivo, self.env.user.sudo().name or ""))[:300]})
        return super()._gz_motor_termo_gerado(termos, acao, dados)

    @gz_despacho
    def _gz_motor_gerar_termo(self, acao, vinculo, dados):
        """A saída assinada pelo próprio dependente (sair pelo próprio, virar titular): o termo de
        exclusão em nome dele. As outras ações: a ponte de sempre (`excluir` → ARQ-Q57)."""
        if acao in ASSINA_O_DEPENDENTE:
            return vinculo.sudo()._gz_motor_termo_de_saida(acao, dados.get("motivo"))
        return super()._gz_motor_gerar_termo(acao, vinculo, dados)


class GzClinicaVinculoTermoDeSaida(models.Model):
    _inherit = "gz.clinica.paciente.convenio"

    def _gz_motor_termo_de_saida(self, acao, motivo=None):
        """O termo de EXCLUSÃO desta saída, para assinar (o evento "exclusao" de sempre,
        `_gz_termo_novo` com `forcar`), com a ação do motor gravada nele: a saída vale quando
        quem assina assinar (o efeito chama o motor). Sair pelo próprio e virar titular: assina o
        dependente (`gz_saida_assina_dependente`, Q49/Q54/Q65)."""
        self.ensure_one()
        contexto = {"gz_saida_assina_dependente": MARCA} if acao in ASSINA_O_DEPENDENTE else {}
        termos = self.sudo().with_context(**contexto)._gz_termo_novo("exclusao", forcar=True)
        if not termos:
            raise UserError(_(
                "O termo de exclusão de %s não pôde ser gerado: confira o CPF de quem assina e o "
                "modelo do termo de exclusão nas Configurações.") % (self.paciente_id.name or ""))
        termos.sudo().write({"gz_motor_acao": acao,
                             "gz_motor_motivo": " ".join(str(motivo or "").split())[:300]})
        return termos

    @api.private
    def _gz_encerrar_abertos_da_familia(self, motivo, vinculos=None):
        """R2 (E5): o termo de saída gerado pelo motor (vale NA assinatura) que leva quem mudou de
        família é encerrado — "Cancelado", com a nota. Só com `vinculos` (a pessoa que mudou)."""
        frases = super()._gz_encerrar_abertos_da_familia(motivo, vinculos=vinculos)
        if vinculos is None:
            return frases
        termos = self.env["gz.contrato"].sudo().search([
            ("gz_motor_acao", "!=", False), ("dependente_vinculo_ids", "in", vinculos.ids),
            ("estado", "in", ("rascunho", "gerado", "em_assinatura"))])
        for termo in termos:
            termo.envio_pendente = False
            termo.action_cancelar()
            termo.message_post(body=_("Encerrado: %s.") % motivo, subtype_xmlid="mail.mt_note")
            frases.append(_("termo %s cancelado") % (termo.name or ""))
        return frases

    @gz_despacho
    def _gz_pedir_saida_por_termo(self, motivo=None):
        """ARQ-Q57: a saída pedida pelo titular, com o termo de exclusão que ELE assina. A Gestão
        de Contratos (quando instalada) gera o termo dela por cima deste ponto."""
        self.ensure_one()
        return self._gz_motor_termo_de_saida("excluir", motivo)
