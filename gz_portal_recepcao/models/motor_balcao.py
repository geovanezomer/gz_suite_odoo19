# -*- coding: utf-8 -*-
"""E5 do motor de família (obra ARQ, F3, etapa 3; `05_desenho_motor.md` §3 "Balcão"): o BALCÃO
pelo motor.

O balcão só COLETA (a pessoa, o "conferi", o CPF de quem assina, o papel ou o celular) e chama a
porta única `gz.clinica.familia` (`previa` / `efetivar`) com o `Ator` do balcão. Nenhuma regra de
família fica aqui; o que é só do balcão — o termo da FR14 para imprimir e o pedido do "Editar
contrato" — entra pelos ganchos do motor:

* `_gz_ator_papeis`: o usuário do balcão tem o papel "recepcao" só se for mesmo da Gestão de
  Contratos (`_gz_rc_eh_recepcao`, lido do banco agora);
* `_gz_motor_termo_aberto`: o termo de saída da FR14 desta família ainda sem assinatura (a recusa
  `termo_aberto` mora no motor);
* `_gz_motor_gerar_termo`: a etapa "termo" das ações do balcão — o termo de exclusão da FR14 (o
  titular assina; ou o próprio dependente, no "Sair do convênio" e no "Virar titular") e, para
  "incluir" (decisão R1 do coordenador) e "alterar", o PEDIDO do "Editar contrato" (o mesmo pedido
  de inclusão: nada de terceiro caminho).

`dados["balcao"]` leva o que só o balcão coleta (fica fora da versão do motor).
"""
import hashlib

from odoo import _, api, models
from odoo.exceptions import UserError

from odoo.addons.gz_base.models.gz_extensao import gz_despacho
from odoo.addons.gz_clinica.models.familia_ator import Ator as AtorMotor
from odoo.addons.gz_clinica.models.familia_motor import CHAVE_ATOR
from odoo.addons.gz_clinica.models.gz_marcas import MARCA

#: a saída assinada pelo PRÓPRIO dependente: a marca do termo da FR14 que diz quem assina a folha
MARCA_DO_TERMO = {"sair_proprio": "gz_rc_pelo_proprio",
                  "virar_titular": "gz_rc_para_ser_titular"}


class GzRecepcaoPortaMotor(models.AbstractModel):
    _inherit = "gz.recepcao.porta"

    @api.model
    def _gz_ator_motor(self, ator):
        """O `Ator` do motor para quem está na área (a unidade escolhida)."""
        return AtorMotor.balcao(ator.usuario, ator.unidade)

    @api.model
    def _gz_chave_motor(self, codigo):
        """A chave do clique duplo do motor (D4) a partir do código de ato da tela (aleatório):
        32 hexadecimais (BUG-1, C2: o formato da chave da prévia), do usuário e do código."""
        return hashlib.sha256(("balcao:%s:%s" % (self.env.uid, codigo)).encode()).hexdigest()[:32]

    @api.model
    def _gz_motor(self, ator, acao, vinculo, dados, versao, codigo):
        """`efetivar` pelo balcão. `versao`: a que a tela mostrou; None (a API em Python, sem
        tela de prévia — o FR14 da exclusão) = a da prévia desta mesma requisição (o motor confere
        todas as regras de novo, sob a trava). Devolve o resultado do motor."""
        Familia = self.env["gz.clinica.familia"]
        ator_motor = self._gz_ator_motor(ator)
        if versao is None:
            versao = Familia.previa(acao, vinculo, ator_motor, dados)["versao"]
        return Familia.efetivar(acao, vinculo, ator_motor, dados=dados, versao=versao or "",
                                chave=self._gz_chave_motor(codigo))


class GzClinicaFamiliaBalcao(models.AbstractModel):
    _inherit = "gz.clinica.familia"

    @gz_despacho
    def _gz_ator_papeis(self, ator):
        if ator.tipo == "balcao":
            usuario = ator.usuario
            return {"recepcao"} if usuario and usuario.sudo()._gz_rc_eh_recepcao() else set()
        return super()._gz_ator_papeis(ator)

    @gz_despacho
    def _gz_motor_termo_aberto(self, titular):
        aberto = titular.sudo()._gz_saidas_abertas_da_familia()[:1] if titular else None
        if aberto:
            return aberto.name or ""
        return super()._gz_motor_termo_aberto(titular)

    @gz_despacho
    def _gz_motor_gerar_termo(self, acao, vinculo, dados):
        if acao in ("incluir", "alterar"):
            return self.env["gz.recepcao.editar"].sudo()._gz_motor_pedido(acao, vinculo, dados)
        balcao = dados.get("balcao") if isinstance(dados, dict) else None
        ator = self.env.context.get(CHAVE_ATOR)
        if not (isinstance(balcao, dict) and isinstance(ator, AtorMotor) and ator.tipo == "balcao"
                and acao in ("excluir",) + tuple(MARCA_DO_TERMO)):
            return super()._gz_motor_gerar_termo(acao, vinculo, dados)
        return self._gz_rc_termo_da_saida(acao, vinculo.sudo(), dados, ator.unidades[:1])

    @gz_despacho
    def _gz_motor_termo_gerado(self, termos, acao, dados):
        """Q-C (C2) e REAUD-1 (C3): a isenção do gestor entra no termo (o dono do termo a grava,
        `super`); o termo da FR14 já tinha o texto gerado (para imprimir na hora) — gera de novo,
        para o papel dizer a isenção (e a multa que fica)."""
        resultado = super()._gz_motor_termo_gerado(termos, acao, dados)
        if acao == "excluir" and str(dados.get("isentar") or "").strip():
            gerados = termos.sudo().filtered(lambda c: c.gz_rc_saida and c.estado == "gerado")
            if gerados:
                gerados._gz_invalidar_documento()
                gerados.action_gerar_documento()
        return resultado

    def _gz_rc_termo_da_saida(self, acao, vinculo, dados, unidade):
        """O termo de exclusão da FR14 desta saída, para imprimir (ou enviar): o titular assina
        ("excluir", também quem sai junto, `dados["junto"]`); o PRÓPRIO dependente assina no
        "Sair do convênio" e no "Virar titular" (Q49/Q56). A ação do motor fica gravada no termo:
        assinado, o efeito é o do motor (a ponte dos termos)."""
        Saida = self.env["gz.recepcao.saida"]
        titular = self._motor_titular_do(vinculo)
        achado = dict(Saida._gz_dados_titular(unidade, "exclusao", titular), tipo="exclusao")
        motivo = dados.get("motivo") or ""
        saem = vinculo | self._motor_junto(vinculo, dados)
        proprio = acao in MARCA_DO_TERMO
        termo = Saida._gz_criar_do_titular(unidade, achado, motivo, saem.ids,
                                           assina_dependente=proprio)
        if proprio:
            termo.sudo().with_context(gz_rc_vira_titular=MARCA).write({MARCA_DO_TERMO[acao]: True})
        termo.sudo().write({"gz_motor_acao": acao, "gz_motor_motivo": motivo[:300]})
        termo.sudo().action_gerar_documento()
        return termo


class GzRecepcaoEditarMotor(models.AbstractModel):
    _inherit = "gz.recepcao.editar"

    @api.model
    def _gz_motor_pedido(self, acao, vinculo, dados):
        """R1 (decisão do coordenador): a inclusão pelo motor e o "Editar contrato" nascem do MESMO
        pedido (`_gz_montar`). "alterar": o formulário que o balcão coletou (`dados["form"]`);
        "incluir" (o backend, o motor): só quem entra (`dados["pessoas"]`, no formato do
        formulário), na unidade do contrato, com o motivo de "sem e-mail" já registrado. Devolve o
        pedido (vazio: só dado livre, já gravado)."""
        if acao == "alterar":
            form = dados.get("form") if isinstance(dados.get("form"), dict) else {}
            if not form:
                raise UserError(_("Confira o formulário do \"Editar contrato\" e envie de novo."))
            unidade = self.env["res.company"].sudo().browse(form.get("unidade_id")).exists()
            return self._gz_montar(
                unidade, vinculo.sudo(), form.get("titular_form"), form.get("dependentes_form"),
                form.get("novos"), form.get("sem_email_motivo"),
                foto_conta=form.get("foto_conta") or b"",
                conta_no_nome=form.get("conta_no_nome") or False, papel=form.get("papel") or False,
                versao_familia=form.get("versao_familia") or None, feito=form.get("feito"))
        titular = vinculo.sudo()
        ator = self.env.context.get(CHAVE_ATOR)
        unidade = (ator.unidades[:1] if isinstance(ator, AtorMotor) and ator.tipo == "balcao"
                   else titular._gz_empresa_da_regra())
        pessoas = dados.get("pessoas") if isinstance(dados.get("pessoas"), list) else []
        papel = bool((dados.get("balcao") or {}).get("papel")) if isinstance(
            dados.get("balcao"), dict) else not titular.paciente_id.phone
        return self._gz_montar(unidade, titular, None, [], pessoas,
                               self._gz_motivo_email_registrado(titular.paciente_id),
                               papel=papel)
