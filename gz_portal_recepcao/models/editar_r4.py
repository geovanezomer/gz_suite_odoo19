# -*- coding: utf-8 -*-
"""R4 (FR4) do "Editar contrato": a TROCA DE UC e a EXCLUSÃO de dependente, por herança.

**Troca de UC** (F5, A4): o aditivo leva o bloco `uc` ({"de", "para"}); quem aplica é o `gz_clinica`
(`gz_aplicar_aditivo`: a família inteira para a UC nova, sem multa, sem readesão, sem reiniciar a
permanência). Aqui, só o que é da Gestão de Contratos: ASSINADO o aditivo com a troca, a tarefa
"Avisar a cooperativa: UC antiga X → nova Y" para cada responsável do autoatendimento da unidade
(parecer 08, POP-05, passo 7: parar na UC antiga e começar na nova, mesma competência) e a nota no
pedido. A tarefa fica no TERMO aditivo (o pedido se encerra na assinatura e o encerramento fecha as
atividades dele).

**Exclusão de dependente** (POP-07): o termo de exclusão que já existe (`gz_contratos_clinica`,
`tipo_termo_exclusao`, o mesmo texto e o Anexo I "Pessoas excluídas") nasce ANTES da saída, marcado
pela área (`gz_rc_exclusao_motivo`, do servidor), e vai ao titular pelo link do pedido. A saída
acontece quando ELE assina (`_gz_efeito_exclusao`): o `gz_clinica` registra a exclusão no histórico
(evento "exclusao", quarentena e trocas contam dali), sem um segundo termo (`gz_termos_desligados`).
O termo de exclusão gerado pela equipe no Odoo (depois de desligar o dependente) continua como
sempre: só registra.
"""
import logging
import re

from markupsafe import Markup, escape

from odoo import _, api, fields, models
from odoo.exceptions import UserError


_logger = logging.getLogger(__name__)

#: o campo do termo que só o servidor grava
CAMPOS_DA_EXCLUSAO = ("gz_rc_exclusao_motivo",)
#: V4 (BUG-01): a linha do lembrete da exclusão (uma por pessoa) e como reconhecê-la
RE_EXCLUSAO = re.compile(r"^exclusão de (.+) da UC (.+)$")


def texto_exclusao(nome, uc):
    return "exclusão de %s da UC %s" % (nome, uc or "-")
XMLID_TIPO_EXCLUSAO = "gz_contratos_clinica.tipo_termo_exclusao"


class GzContratoEditarR4(models.Model):
    _inherit = "gz.contrato"

    gz_rc_exclusao_motivo = fields.Char(
        "Exclusão pela Gestão de Contratos (motivo)", readonly=True, copy=False,
        help="O termo de exclusão foi gerado pela Gestão de Contratos ANTES da saída: o dependente "
             "sai quando o titular assina. Vazio: o termo de sempre (só registra a saída).")

    def _gz_rc_exclusao_so_do_servidor(self, vals_list):
        if not self.env.su and any(set(CAMPOS_DA_EXCLUSAO) & set(vals) for vals in vals_list):
            raise UserError(_("A exclusão pela Gestão de Contratos é gravada só pelo sistema."))

    @api.model_create_multi
    def create(self, vals_list):
        self._gz_rc_exclusao_so_do_servidor(vals_list)
        return super().create(vals_list)

    def write(self, vals):
        self._gz_rc_exclusao_so_do_servidor([vals])
        return super().write(vals)

    @api.model
    def default_get(self, campos):
        return super().default_get([c for c in campos if c not in CAMPOS_DA_EXCLUSAO])

    # ── exclusão: vale ao assinar ───────────────────────────────────────
    def _gz_rc_saem(self):
        """Os dependentes que ESTE termo da área tira da família (ainda ativos)."""
        self.ensure_one()
        return self.sudo().dependente_vinculo_ids.filtered("ativo")

    def _gz_rc_conferir_exclusao(self):
        """A regra da área de novo, AGORA: cada um ainda é dependente desta família e sem multa
        nem permanência pendente (o `gz_clinica`)."""
        self.ensure_one()
        titular = self.sudo().vinculo_id
        Editar = self.env["gz.recepcao.editar"]
        familia = Editar._gz_familia(titular) if titular else titular.browse()
        for dep in self._gz_rc_saem():
            if dep not in familia:
                raise UserError(_("%s não é mais dependente desta família.")
                                % dep.paciente_id.name)
            dep.sudo()._gz_exigir_saida_livre()     # Q60: a recusa única do núcleo

    def _gz_validar_efeito_exclusao(self):
        if self.gz_rc_exclusao_motivo:
            self._gz_rc_conferir_exclusao()

    # ── E3 (obra ARQ F3): o termo da área diz ao motor de família o que faz ─────
    def _gz_motor_acao_do_termo(self):
        """O termo de exclusão da área (com o motivo da saída) tira os dependentes dele: "excluir"
        no motor (a ação de sempre deste termo, inclusive dos termos em voo)."""
        acao = super()._gz_motor_acao_do_termo()
        termo = self.sudo()
        if acao or termo.efeito != "exclusao" or not termo.gz_rc_exclusao_motivo:
            return acao
        return "excluir"

    def _gz_motor_motivo_do_termo(self):
        return super()._gz_motor_motivo_do_termo() or self.sudo().gz_rc_exclusao_motivo or ""

    def _gz_efeito_exclusao(self):
        """A saída é feita pelo MOTOR (a ponte dos termos, `gz_contratos_clinica/motor_termo.py`:
        a conferência — ainda desta família, Q60 — e o caminho de sempre do vínculo, sem um
        segundo termo). Aqui fica só o que é da área: o lembrete "avise a cooperativa"."""
        saem = self._gz_rc_saem() if self.gz_rc_exclusao_motivo \
            else self.env["gz.clinica.paciente.convenio"]
        resultado = super()._gz_efeito_exclusao()
        if self.gz_rc_exclusao_motivo:
            self._gz_rc_avisar_cooperativa_exclusao(saem.filtered(lambda v: not v.ativo))
        return resultado

    def _gz_rc_avisar_cooperativa_exclusao(self, saem):
        """R4c (decisão do dono): a comunicação com a cooperativa é MANUAL, da recepcionista —
        nada de atividade, e-mail ou fila. Assinada a exclusão, o pedido ganha o LEMBRETE "avise a
        cooperativa — exclusão de <dependente> da UC X", que a área mostra até "Já avisei"."""
        self.ensure_one()
        vinculo = self.sudo().vinculo_id
        uc = vinculo.uc_id.numero or vinculo.numero_identificacao or "-"
        # V4 (BUG-01): uma linha por pessoa — a saída desfeita tira só a linha de quem voltou
        feito = False
        for pessoa in saem.sudo().paciente_id:
            feito = self._gz_rc_lembrar_cooperativa(texto_exclusao(pessoa.name or "-", uc)) \
                or feito
        return feito

    def _gz_rc_pedido_do_termo(self):
        """O pedido do autoatendimento deste termo (o que guarda o lembrete), ou vazio."""
        self.ensure_one()
        contrato = self.sudo()
        return self.env["gz.clinica.adesao"].sudo().search(
            ["|", ("termo_ids", "in", contrato.ids), ("contrato_id", "=", contrato.id)], limit=1)

    def _gz_rc_lembrar_cooperativa(self, texto):
        """Acrescenta o lembrete ao pedido deste termo (o que a área mostra) e a nota."""
        self.ensure_one()
        pedido = self._gz_rc_pedido_do_termo()
        if not pedido:
            return False
        return pedido._gz_rc_coop_acrescentar(texto, self.sudo().name)

    # ── troca de UC: avisar a cooperativa ──────────────────────────────
    def _gz_efeito_aditivo(self):
        resultado = super()._gz_efeito_aditivo()
        uc = (self.sudo().gz_aditivo_dados or {}).get("uc")
        if uc:
            self._gz_rc_avisar_cooperativa(uc)
        return resultado

    def _gz_rc_avisar_cooperativa(self, uc):
        """R4c (decisão do dono): o LEMBRETE "avise a cooperativa — UC antiga X → nova Y" na área
        (sem atividade, e-mail nem fila; a recepcionista avisa e marca "Já avisei")."""
        self.ensure_one()
        return self._gz_rc_lembrar_cooperativa(_("UC antiga %(de)s → nova %(para)s") % {
            "de": uc.get("de") or "-", "para": uc.get("para") or "-"})


class GzClinicaAdesaoExclusao(models.Model):
    _inherit = "gz.clinica.adesao"

    # R4c: o lembrete MANUAL de avisar a cooperativa (troca de UC e exclusão assinadas)
    gz_rc_coop_lembrete = fields.Text(
        "Lembrete: avisar a cooperativa", readonly=True, copy=False,
        help="O que a recepção precisa avisar à cooperativa (troca de UC, exclusão), uma linha por "
             "aviso. A recepção avisa e responde \"Sim\" ao \"Já enviou?\" (nota no histórico).")
    gz_rc_coop_avisado_em = fields.Datetime("Cooperativa avisada em", readonly=True, copy=False)
    gz_rc_coop_avisado_por_id = fields.Many2one("res.users", "Cooperativa avisada por",
                                                readonly=True, copy=False)

    gz_rc_exclusao = fields.Boolean(
        "Exclusão de dependente (Editar contrato)", readonly=True, copy=False,
        help="Pedido do \"Editar contrato\" com o termo de exclusão: o dependente sai quando o "
             "titular assina. Sem multa nem permanência pendente para ele (senão, é com o "
             "gestor).")

    def _gz_rc_coop_acrescentar(self, texto, origem):
        """Acrescenta a linha `texto` ao lembrete "avise a cooperativa" deste pedido (o aviso é
        MANUAL: a recepção avisa e responde "Já enviou?") e a nota no histórico."""
        self.ensure_one()
        pedido = self.sudo()
        linhas = [linha for linha in (pedido.gz_rc_coop_lembrete or "").split("\n") if linha]
        if texto not in linhas:
            linhas.append(texto)
        pedido.write({"gz_rc_coop_lembrete": "\n".join(linhas), "gz_rc_coop_avisado_em": False,
                      "gz_rc_coop_avisado_por_id": False})
        pedido.message_post(body=_("Lembrete na Gestão de Contratos: avise a cooperativa — "
                                   "%(t)s (%(o)s). A recepção avisa e responde \"Já enviou?\".")
                            % {"t": texto, "o": origem},
                            message_type="notification", subtype_xmlid="mail.mt_note",
                            author_id=self.env.ref("base.partner_root").id)
        return True

    def _gz_rc_coop_tirar_exclusao(self, nome):
        """V4 (BUG-01): tira `nome` das linhas "exclusão de … da UC …" AINDA NÃO AVISADAS deste
        pedido (a linha de várias pessoas, do lembrete antigo, perde só o nome). True se tirou."""
        self.ensure_one()
        pedido = self.sudo()
        novas, tirou = [], False
        for linha in (pedido.gz_rc_coop_lembrete or "").split("\n"):
            achado = RE_EXCLUSAO.match(linha.strip())
            if achado and nome in achado.group(1).split(", "):
                tirou = True
                resto = [n for n in achado.group(1).split(", ") if n != nome]
                if resto:
                    novas.append(texto_exclusao(", ".join(resto), achado.group(2)))
                continue
            if linha.strip():
                novas.append(linha)
        if tirou:
            pedido.write({"gz_rc_coop_lembrete": "\n".join(novas) or False})
            pedido.message_post(body=_("Lembrete da cooperativa: saiu \"exclusão de %s\" — a "
                                       "saída foi desfeita antes do aviso (nada a avisar).") % nome,
                                message_type="notification", subtype_xmlid="mail.mt_note",
                                author_id=self.env.ref("base.partner_root").id)
        return tirou

    # ── R3-B1: o pedido que é prova não se apaga ───────────────────────
    def _gz_rc_e_prova(self):
        """Tem correção registrada (`gz.recepcao.correcao`) ou termo assinado."""
        self.ensure_one()
        registro = self.sudo()
        return bool(registro.gz_rc_correcao_ids or (registro.termo_ids | registro.contrato_id)
                    .filtered(lambda c: c.estado == "assinado"))

    def unlink(self):
        """Apagar o pedido com correção registrada ou termo assinado levava a prova junto (R3-B1).
        Pela tela ou RPC: recusado, "arquive em vez de apagar" (encerre). Na limpeza do sistema
        (LGPD, `sudo`, a rotina do autoatendimento): esses pedidos ficam de fora, o resto segue."""
        provas = self.filtered(lambda rec: rec._gz_rc_e_prova())
        if provas and not self.env.su:
            raise UserError(_(
                "O pedido %s tem correção registrada ou termo assinado: é prova do contrato e não "
                "se apaga. Arquive em vez de apagar (encerre o pedido).")
                % ", ".join(provas.sudo().mapped("name")))
        if provas:
            _logger.info("Gestão de Contratos: %d pedido(s) com prova ficam fora da limpeza: %s",
                         len(provas), provas.ids)
        return super(GzClinicaAdesaoExclusao, self - provas).unlink()

    def _gz_rc_termo_exclusao(self, saem, motivo):
        """O termo de exclusão (o de sempre, do `gz_contratos_clinica`) para estes dependentes,
        ANTES da saída, marcado pela área. Devolve o termo (envio pendente)."""
        self.ensure_one()
        registro = self.sudo()
        vinculo = registro.titular_vinculo_id.sudo()
        tipo = self.env.ref(XMLID_TIPO_EXCLUSAO, raise_if_not_found=False)
        Modelo = self.env["gz.contrato.modelo"].sudo()
        modelo = Modelo.browse(int(self.env["ir.config_parameter"].sudo().get_param(
            "gz_termos.exclusao_modelo_id", "0") or 0)).exists() or tipo.modelo_id
        versao = modelo.versao_atual_id if modelo else False
        if not tipo or not versao:
            raise UserError(_("O modelo do termo de exclusão não está configurado (Contratos › "
                              "Modelos). Fale com o gestor."))
        empresa = registro._gz_empresa()
        termo = vinculo.with_company(empresa)._gz_termo_criar(tipo, versao, vinculo, saem.sudo())
        if not termo:
            raise UserError(_("O termo de exclusão não pôde ser gerado. Fale com o gestor."))
        termo.sudo().write({"gz_rc_exclusao_motivo": (motivo or _("Pedido do titular"))[:120]})
        return termo
