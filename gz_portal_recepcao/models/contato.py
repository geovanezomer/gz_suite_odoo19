# -*- coding: utf-8 -*-
"""Obra 0811 (R-SEG parte 2) — o contato na Gestão de Contratos.

**"Atualizar contato"** (itens 9–11; PRD §3 R1, §5-B; CD-1): o TITULAR com contrato assinado no
sistema novo (o vínculo do "Editar contrato", `gz.recepcao.editar._gz_vinculo`: ativo, de um
convênio desta unidade) troca o celular e/ou o e-mail no balcão. A área só chama a porta ÚNICA do
núcleo (`res.partner._gz_atualizar_contato`, `como="presente"`, com o documento conferido): o
código vai ao contato NOVO e a pessoa o digita no aparelho DELA, na página pública do núcleo
(`/contato/confirmar/<token>`). **A área nunca vê, recebe, guarda nem registra o código** (o veto
`codigo_digitado_pela_recepcao`). A troca que a recepcionista acompanha é a que ELA começou, desta
unidade e deste contato (senão o 404 neutro). O contato anterior nunca aparece (CD-2).

Pedido NÃO assinado: o contato muda no "Corrigir" (O7 do dono, `acoes_r3.py`, `slot_corrigir_contato`).

**"Não fui eu"** → só o gestor (`_gz_contato_regras`, `so_gestor`): um pedido com o CPF da pessoa
bloqueado pela recepção ("alguém disse que não fez este pedido") deixa a troca com o gestor — o
texto não diz de qual unidade nem de qual pedido.

**SEG-1 (lado da recepcionista):** a conta padrão do portal (`/my/address/submit`) não muda o nome,
o celular, o e-mail nem o CPF de quem é da Gestão de Contratos (`_gz_portal_campos_travados`, o
gancho do N1b) — a identidade exibida da recepcionista é do administrador (R1-B1).
"""
from datetime import timedelta

from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError

from odoo.addons.gz_clinica.models.contato import celular_para_tela, primeiro_nome
from odoo.addons.gz_clinica.models.contato_troca import (
    CODIGO_MINUTOS, ENVIOS_MAX, MOTIVO_NAO_PEDI, MOTIVO_TENTATIVAS, MOTIVO_VENCEU,
    REENVIO_INTERVALO_S)
from odoo.addons.gz_clinica_adesao.models.adesao import so_digitos

#: a origem que o registro da troca guarda (o backend põe "Odoo")
ORIGEM = "Gestão de Contratos"
#: PRD §5-B15c
TEXTO_NAO_FUI_EU = ("Este cadastro está bloqueado desde %(d)s: alguém disse que não fez um pedido "
                    "com este CPF. A troca de contato fica com o gestor.")
#: SEG-1: o que a conta do portal responde à recepcionista
TEXTO_RECEPCIONISTA = ("Na Gestão de Contratos, o nome, o e-mail e o telefone da recepcionista são "
                       "alterados só pelo administrador.")
#: PRD §5-B12 / B11
TEXTO_VENCEU = "O código venceu (%s minutos). Nada foi trocado." % CODIGO_MINUTOS
TEXTO_NAO_PEDI = ("A pessoa tocou em 'Não pedi esta troca' no celular. Nada foi trocado. Confira o "
                  "número com ela.")


class ResPartnerContatoArea(models.Model):
    _inherit = "res.partner"

    # ── "Não fui eu" → só o gestor (ENG-CONTATO §3, implementador 3) ───
    def _gz_rc_suspeita(self):
        """O pedido mais recente com o CPF desta pessoa (ou dela como titular) marcado "Não fui
        eu" pela recepção (`gz_rc_suspeita_em`) — ou vazio. Em `sudo`: a marca pode ser de outra
        unidade (o texto não diz qual)."""
        self.ensure_one()
        pessoa = self.sudo()
        cpf = so_digitos(pessoa.vat or "")
        dominio = [("gz_rc_suspeita_em", "!=", False)] + (
            ["|", ("titular_id", "=", pessoa.id), ("cpf", "=", cpf)] if len(cpf) == 11
            else [("titular_id", "=", pessoa.id)])
        return self.env["gz.clinica.adesao"].sudo().with_context(active_test=False).search(
            dominio, order="gz_rc_suspeita_em desc, id desc", limit=1)

    def _gz_contato_regras(self, como, unidade, autor):
        regras = super()._gz_contato_regras(como, unidade, autor)
        if not regras.get("so_gestor"):
            suspeita = self._gz_rc_suspeita()
            if suspeita:
                regras["so_gestor"] = self.env._(TEXTO_NAO_FUI_EU, d=suspeita._gz_hora_local(
                    suspeita.gz_rc_suspeita_em, "%d/%m"))
        return regras

    # ── SEG-1: a conta do portal da recepcionista ──────────────────────
    def _gz_rc_eh_da_area(self):
        """Este contato é de um usuário da Gestão de Contratos (ativo ou não: o arquivado volta com a
        senha de antes)?"""
        self.ensure_one()
        return bool(self.sudo().with_context(active_test=False).user_ids.filtered(
            lambda u: u._gz_rc_tem_grupo()))

    def _gz_portal_campos_travados(self):
        travados = super()._gz_portal_campos_travados()
        if self._gz_rc_eh_da_area():
            travados = travados | self._GZ_PORTAL_CONTATO | self._GZ_PORTAL_IDENTIDADE
        return travados

    def _gz_portal_texto_contato(self):
        if self._gz_rc_eh_da_area():
            return self.env._(TEXTO_RECEPCIONISTA)
        return super()._gz_portal_texto_contato()

    def _gz_portal_texto_identidade(self):
        if self._gz_rc_eh_da_area():
            return self.env._(TEXTO_RECEPCIONISTA)
        return super()._gz_portal_texto_identidade()

    def _gz_contato_trocado(self, troca):
        """Revisão p2 (Minor 6): a troca começada na Gestão de Contratos e confirmada no aparelho
        da pessoa entra no registro da área NA HORA (`contato_trocou`, com quem a começou) — sem
        depender de a recepcionista reabrir a situação. Sem IP nem navegador: a confirmação é do
        aparelho da pessoa."""
        revogados = super()._gz_contato_trocado(troca)
        troca = troca.sudo()
        if troca.origem == ORIGEM and troca.autor_id:
            self.env["gz.recepcao.contato"]._gz_registrar_confirmada_por(troca)
        return revogados

    def _gz_portal_texto_travado(self, campos):
        if self._gz_rc_eh_da_area():
            return self.env._(TEXTO_RECEPCIONISTA)
        return super()._gz_portal_texto_travado(campos)


class GzRecepcaoContato(models.AbstractModel):
    _name = "gz.recepcao.contato"
    _description = "Gestão de Contratos: Atualizar contato (só pelo servidor)"

    # ── quem ───────────────────────────────────────────────────────────
    @api.model
    def _gz_vinculo(self, ator, vinculo_id):
        """O vínculo de TITULAR ativo, desta unidade, com contrato assinado — a mesma regra do
        "Editar contrato" — ou vazio (404 neutro)."""
        return self.env["gz.recepcao.editar"]._gz_vinculo(ator, vinculo_id)

    @api.model
    def _gz_url(self, vinculo, unidade):
        """O endereço do "Atualizar contato" deste vínculo, quando ele vale aqui (ou "")."""
        editar = self.env["gz.recepcao.editar"]._gz_url(vinculo, unidade)
        return editar + "/contato" if editar else ""

    @api.model
    def _gz_troca(self, ator, vinculo, troca_id):
        """A troca que ESTA recepcionista começou, nesta unidade, para este titular — ou vazio."""
        Troca = self.env["gz.clinica.contato.troca"].sudo()
        if not isinstance(troca_id, int) or not vinculo or not ator.unidade:
            return Troca.browse()
        return Troca.search([("id", "=", troca_id), ("partner_id", "=", vinculo.paciente_id.id),
                             ("company_id", "=", ator.unidade.id),
                             ("autor_id", "=", self.env.uid)], limit=1)

    # ── a gaveta ───────────────────────────────────────────────────────
    @api.model
    def _gz_form(self, ator, vinculo):
        """O que a gaveta mostra: o contato de HOJE inteiro (B3), o que impede a troca por aqui
        (B15, com o motivo para o "Registrar para o gestor") e a espera de 7 dias que já corre."""
        pessoa = vinculo.paciente_id.sudo()
        unidade = ator.unidade
        situacao = pessoa._gz_contato_situacao(unidade, self.env.user)
        regras = situacao["regras"] or {}
        recusa, motivo_gestor = regras.get("impedimento") or regras.get("so_gestor") or "", ""
        if recusa:
            motivo_gestor = "outro"
        else:
            recente = pessoa._gz_contato_trocas_recentes()[:1]
            if recente:
                recusa, motivo_gestor = pessoa._gz_texto_90_dias(recente, unidade), "outro"
        espera = pessoa._gz_contato_espera_dias()
        return {
            "vinculo_id": vinculo.id, "nome": pessoa.name or "",
            "primeiro": primeiro_nome(pessoa.name) or pessoa.name or "",
            "celular": celular_para_tela(pessoa.phone or "") or (pessoa.phone or ""),
            "email": pessoa.email or "", "recusa": recusa, "motivo_gestor": motivo_gestor,
            "pendente": situacao["pendente"],
            "espera_ate": espera["ultimo_dia"].strftime("%d/%m") if espera else "",
        }

    @api.model
    def _gz_iniciar(self, ator, vinculo, celular, email, documento, codigo):
        """"Enviar o código": `{"ok", "repetido", "erro", "troca"}`. A recusa do núcleo (B14/B15)
        volta como `erro` e fica no registro (`contato_negado`); o envio, `contato_codigo` (o
        número da troca, nunca o contato nem o código)."""
        Ato = self.env["gz.recepcao.ato"]
        Log = self.env["gz.recepcao.log"]
        Troca = self.env["gz.clinica.contato.troca"].sudo()
        unidade = ator.unidade
        pessoa = vinculo.paciente_id.sudo()
        if not Ato._gz_valido(codigo):
            return {"ok": False, "repetido": False, "erro": "Recarregue a página e tente de novo.",
                    "troca": Troca.browse()}
        try:
            with self.env.cr.savepoint():
                if not Ato._gz_marcar(codigo, "contato_codigo"):
                    # o mesmo formulário de novo (duplo envio): a troca que ele já começou
                    troca = Troca.search([("partner_id", "=", pessoa.id),
                                          ("company_id", "=", unidade.id),
                                          ("autor_id", "=", self.env.uid)], limit=1)
                    return {"ok": bool(troca), "repetido": True, "troca": troca,
                            "erro": "" if troca else "Recarregue a página e tente de novo."}
                troca = pessoa.with_context(gz_contato_origem=ORIGEM)._gz_atualizar_contato(
                    celular=celular or None, email=email or None, autor=self.env.user,
                    unidade=unidade, como="presente", documento_conferido=bool(documento))
                troca = troca.sudo()
                Log._gz_registrar("contato_codigo", empresa=unidade, campo=troca.name)
        except AccessError:
            Log._gz_registrar("contato_negado", empresa=unidade)
            return {"ok": False, "repetido": False, "troca": Troca.browse(),
                    "erro": "Não deu para fazer isto agora. Volte para a lista."}
        except UserError as erro:
            from .acoes import texto_do_erro
            Log._gz_registrar("contato_negado", empresa=unidade)
            return {"ok": False, "repetido": False, "troca": Troca.browse(),
                    "erro": texto_do_erro(erro)}
        return {"ok": True, "repetido": False, "erro": "", "troca": troca}

    @api.model
    def _gz_situacao(self, troca, vinculo):
        """O que a gaveta mostra depois do "Enviar o código" (B9–B12). Nada do contato anterior;
        o contato NOVO só para quem começou a troca (a mesma recepcionista que o digitou)."""
        troca = troca.sudo()
        pessoa = vinculo.paciente_id.sudo()
        fuso = troca.company_id._gz_fuso()
        agora = fields.Datetime.now()

        def local(momento, formato="%H:%M"):
            return fields.Datetime.context_timestamp(
                troca.with_context(tz=fuso.zone), momento).strftime(formato) if momento else ""

        destinos = []
        if troca.trocou_celular:
            destinos.append(celular_para_tela(troca.novo_telefone or "") or troca.novo_telefone)
        if troca.trocou_email:
            destinos.append(troca.novo_email or "")
        saida = {"troca_id": troca.id, "estado": troca.estado, "numero": troca.name or "",
                 "primeiro": primeiro_nome(pessoa.name) or pessoa.name or "",
                 "destinos": " e ".join(d for d in destinos if d), "enviado_as":
                 local(troca.codigo_enviado_em), "pode_reenviar": False, "reenviar_em": "",
                 "aviso": "", "linhas": [], "faltam": []}
        if troca.estado == "aguardando":
            if troca.codigo_validade and troca.codigo_validade <= agora:
                saida["aviso"] = self.env._(TEXTO_VENCEU)
            # V4 (ENG-02): o "Reenviar" só ESPELHA os limites da própria troca, que são do núcleo
            # (3 envios, 1 minuto entre eles); a área não põe teto seu
            pode_em = (troca.codigo_enviado_em or agora) + timedelta(seconds=REENVIO_INTERVALO_S)
            saida["pode_reenviar"] = troca.codigo_envios < ENVIOS_MAX and agora >= pode_em
            if troca.codigo_envios < ENVIOS_MAX and agora < pode_em:
                saida["reenviar_em"] = local(pode_em)
            saida["faltam"] = troca._gz_canais_faltando()
        elif troca.estado == "confirmada":
            if troca.trocou_celular:
                saida["linhas"].append(self.env._("Celular agora: %s.", celular_para_tela(
                    pessoa.phone or "") or pessoa.phone or ""))
            if troca.trocou_email:
                saida["linhas"].append(self.env._("E-mail agora: %s.", pessoa.email or ""))
            # o resumo do núcleo diz "aceito pelo provedor/servidor" quando o aviso saiu
            if "aceito pelo" in (troca.aviso_antigo or ""):
                saida["linhas"].append(self.env._(
                    "O contato antigo recebeu um aviso, sem dados pessoais."))
            saida["linhas"].append(self.env._(
                "Links e códigos enviados ao contato antigo deixaram de valer."))
            espera = troca._gz_espera_dias()
            if espera:
                # V4 (conselho V3, BUG-03 no núcleo): a espera ficou só no cancelamento
                saida["linhas"].append(self.env._(
                    "Até %s, cancelamento só aqui no balcão.",
                    espera["ultimo_dia"].strftime("%d/%m")))
        else:
            motivo = troca.motivo_fim or ""
            if motivo == MOTIVO_NAO_PEDI:
                saida["aviso"] = self.env._(TEXTO_NAO_PEDI)
            elif motivo == MOTIVO_VENCEU:
                saida["aviso"] = self.env._(TEXTO_VENCEU)
            elif motivo == MOTIVO_TENTATIVAS:
                saida["aviso"] = self.env._(motivo)
            else:
                saida["aviso"] = motivo or self.env._("Nada foi trocado.")
        return saida

    @api.model
    def _gz_registrar_confirmada(self, ator, troca):
        """Rede: a troca confirmada que ainda não está no registro da área (o gancho
        `_gz_contato_trocado` já grava na confirmação) — uma linha por troca."""
        troca = troca.sudo()
        if troca.estado == "confirmada":
            self._gz_registrar_confirmada_por(troca)

    @api.model
    def _gz_registrar_confirmada_por(self, troca):
        """`contato_trocou` (uma vez por troca), com QUEM começou a troca e a unidade dela."""
        Log = self.env["gz.recepcao.log"].sudo()
        if Log.search_count([("ato", "=", "contato_trocou"), ("campo", "=", troca.name)],
                            limit=1):
            return False
        autor = troca.autor_id.sudo()
        Log.create({"ato": "contato_trocou", "usuario_id": autor.id,
                    "usuario_nome": (autor.name or "")[:120],
                    "usuario_login": (autor.login or "")[:120],
                    "empresa_id": troca.company_id.id, "campo": troca.name})
        return True

    @api.model
    def _gz_reenviar(self, ator, troca, codigo):
        """"Reenviar": código E link novos ao contato novo (o núcleo: 3 envios, 1 minuto entre
        eles). `{"ok", "erro"}`."""
        Ato = self.env["gz.recepcao.ato"]
        if not Ato._gz_valido(codigo):
            return {"ok": False, "erro": "Recarregue a página e tente de novo."}
        if not Ato._gz_marcar(codigo, "contato_reenviou"):
            return {"ok": True, "erro": ""}
        resposta = troca.sudo()._gz_reenviar_codigo()
        if resposta["ok"]:
            self.env["gz.recepcao.log"]._gz_registrar("contato_codigo", empresa=ator.unidade,
                                                     campo=troca.name)
        return {"ok": resposta["ok"], "erro": resposta["erro"]}

    @api.model
    def _gz_cancelar(self, ator, troca, codigo):
        """"Corrigir o número" / "Cancelar": a troca que espera termina (nada foi trocado); a
        gaveta volta ao formulário."""
        Ato = self.env["gz.recepcao.ato"]
        if Ato._gz_valido(codigo) and Ato._gz_marcar(codigo, "contato_cancelou"):
            troca.sudo()._gz_cancelar(self.env._(
                "Cancelada na Gestão de Contratos por %s. Nada foi trocado.", self.env.user.name))
        return True


class GzRecepcaoConsultaContato(models.AbstractModel):
    _inherit = "gz.recepcao.consulta"

    @api.model
    def _gz_ficha_extra(self, pedido):
        """O que o `slot_ficha_contato` mostra (PRD §2.2, H2/H3): `extra["contato"]` =
        `{"url", "numero_errado", "desfazer"}`. Na ficha de CONFERÊNCIA ("Para conferir") o
        "Atualizar contato" não aparece (PRD §2.3: o pedido assinado já provou o contato). No
        andamento: o titular com contrato assinado → o "Atualizar contato" dele; o cadastro novo
        ainda não assinado → o "Corrigir" (O7: o contato muda ali)."""
        extra = super()._gz_ficha_extra(pedido)
        registro = pedido.sudo()
        unidade = registro.company_id
        contato = {"url": "", "numero_errado": "", "desfazer": ""}
        if unidade and not registro.filtered_domain(self._gz_dominio_aba(unidade, "conferir")):
            url = self.env["gz.recepcao.contato"]._gz_url(registro.titular_vinculo_id, unidade)
            if not url and registro.tipo == "cadastro" and not registro._gz_titular_ja_assinou() \
                    and self.env["gz.recepcao.acao"]._gz_pode_corrigir(registro)[0]:
                url = "/recepcao/contratos/pedido/%d/corrigir" % registro.id
            contato["url"] = url
        marca = registro._gz_numero_errado_marca()
        if marca and unidade and marca.company_id != unidade:
            # revisão p2 (Minor 2, R2-B1): a marca de OUTRA unidade — sem o nome de quem marcou
            contato["numero_errado"] = self.env._(
                "Número marcado como errado em %s. Atualize o contato para reenviar.",
                marca._gz_hora_local(marca.numero_errado_em, "%d/%m"))
        else:
            contato["numero_errado"] = registro._gz_numero_errado_texto()
        if self.env["gz.recepcao.acao"]._gz_pode_desfazer_numero_errado(registro):
            contato["desfazer"] = "/recepcao/contratos/pedido/%d/numero_errado/desfazer" \
                % registro.id
        return dict(extra, contato=contato)
