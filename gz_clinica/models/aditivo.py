# -*- coding: utf-8 -*-
"""O efeito do TERMO ADITIVO no contrato do convênio (FR3, 22/10/2026; D-R4 e A4 da Gestão de
Contratos).

O aditivo revisa DADOS de quem já é associado — o nome, o nascimento e o endereço do titular; o
nome, o nascimento, o CPF e a filiação dos dependentes ativos — e só vale quando o
titular o assina (o documento e a assinatura são do `gz_contratos_clinica`; aqui, só o efeito no
cadastro). **Não é readesão nem troca de plano:** a data de adesão, o plano, a permanência, a
multa e o aceite do contrato NÃO mudam (A4). O contrato assinado antes continua sendo a prova da
adesão; o aditivo é a prova da retificação.

Regras:
* lista FECHADA de campos (`CAMPOS_TITULAR_ADITIVO`, `CAMPOS_DEPENDENTE_ADITIVO`): nenhum outro
  dado do cadastro entra por aqui (telefone, e-mail, CPF do titular e convênio ficam de fora — o
  celular e o CPF do titular são travados na recepção);
* **o e-mail saiu do aditivo** (Q6, obra 0811): contato não é cláusula, e o e-mail digitado no
  "Editar" virava, na assinatura, o e-mail do cadastro — sem prova nenhuma, e daí em diante todo
  código do CPF ia para ele (BUG-03). O e-mail, como o celular, só muda pelo "Atualizar contato"
  (código no e-mail novo). O aditivo feito ANTES, que ainda traz o e-mail (CD-5), é assinado e
  aplicado sem ele: nota na ficha e atividade "Chame para o Atualizar contato";
* **troca de UC** (FR4, 22/10/2026; F5 e A4 da Gestão de Contratos): o bloco `uc` ({"de", "para"})
  passa a família INTEIRA (o titular, os dependentes ativos e os que aguardam aprovação) para a UC
  nova de uma vez — `numero_identificacao` e `uc_id` (a UC da lista importada da cooperativa, se
  existir; senão vazio, nunca a UC antiga). Pelo caminho de gravação de sistema
  (`gz_transferencia`): **sem multa, sem readesão, sem evento de saída e entrada, sem reiniciar a
  permanência nem o prazo de uso** (A4: a data de adesão e o início do contrato não mudam). Recusa
  a UC que já tem titular de OUTRA família no MESMO convênio (`gz_uc_em_outra_familia`, a leitura
  do núcleo; D11, onda 1: em outro convênio só o alerta) e a troca cujo
  "de" já não é a UC do contrato (alguém trocou no meio do caminho). As linhas da família ficam
  travadas durante a troca (a remessa da cooperativa que chegar junto espera);
* só o titular ATIVO, e só dependentes ATIVOS da família dele no MESMO convênio;
* tudo numa gravação (savepoint de quem chama: o `_gz_aplicar_efeito` do contrato); o histórico
  do contrato ganha o evento "Aditivo ao contrato" com os rótulos do que mudou (sem os valores) e
  a ficha do titular, a nota;
* API em Python (o efeito do contrato chama em `sudo`), nunca RPC: `@api.private`.
"""
from datetime import date

from markupsafe import Markup

from odoo import _, api, models
from odoo.exceptions import UserError

from .familia_trava import ESPERA_TRAVA_FAMILIA
from .gestor_caixa import TIPO_GESTOR
from .gz_marcas import MARCA
from .uc import so_digitos

#: o que o aditivo pode mudar no cadastro do TITULAR (sem o e-mail desde a obra 0811 — Q6)
CAMPOS_TITULAR_ADITIVO = ("name", "data_nascimento", "sexo", "zip", "street", "street2",
                          "city", "state_id")
#: CD-5: o e-mail que um aditivo feito antes da obra 0811 ainda traz — lido só para avisar
CAMPO_EMAIL_ANTIGO = "email"
#: e no de cada DEPENDENTE ativo da família
CAMPOS_DEPENDENTE_ADITIVO = ("name", "data_nascimento", "vat", "gz_nome_mae", "gz_nome_pai")
CAMPOS_DATA = ("data_nascimento",)
#: o tamanho da UC (só os dígitos): a mesma régua do autoatendimento (4 a 20)
UC_MINIMO, UC_MAXIMO = 4, 20
#: quanto a troca de UC espera pela trava das linhas da família: `familia_trava.ESPERA_TRAVA_FAMILIA`


def _valor_json(pessoa, campo):
    """O valor de `campo` do cadastro de `pessoa` no formato do `gz_mudancas` (O3B): data em ISO,
    relação pelo id, vazio = None; o resto como está (texto)."""
    valor = pessoa[campo]
    if isinstance(valor, models.BaseModel):
        return valor.id or None
    if isinstance(valor, date):
        return valor.isoformat()
    return valor if valor not in (False, "") else None


class VinculoAditivo(models.Model):
    _inherit = "gz.clinica.paciente.convenio"

    @api.model
    def _gz_aditivo_valores(self, valores, permitidos):
        """Os valores de um bloco do aditivo, só os campos da lista, já no formato do cadastro."""
        if not isinstance(valores, dict):
            return {}
        saida = {}
        Partner = self.env["res.partner"]
        for campo, valor in valores.items():
            if campo not in permitidos or campo not in Partner._fields:
                raise UserError(_("O aditivo não muda o campo \"%s\".") % campo)
            if campo in CAMPOS_DATA and valor:
                valor = date.fromisoformat(str(valor))
            elif campo == "state_id":
                valor = int(valor) if valor else False
            elif isinstance(valor, str):
                valor = " ".join(valor.split()) or False
            saida[campo] = valor or False
        return saida

    @api.private
    def gz_aplicar_aditivo(self, dados, evidencia=""):
        """Aplica o aditivo assinado ao cadastro do titular e dos dependentes.

        `dados`: {"titular": {campo: valor}, "dependentes": {"<id do vínculo>": {campo: valor}},
        "rotulos": [texto]} — os valores no formato do cadastro (datas em ISO). Devolve True."""
        self.env["gz.clinica.papeis.mixin"]._gz_exigir_papel(
            ("recepcao", "admin"), "gz_aplicar_aditivo")
        self.ensure_one()
        vinculo = self.sudo()
        if vinculo.tipo_titularidade != "titular" or not vinculo.ativo:
            raise UserError(_("O aditivo vale só para o titular ativo do convênio."))
        dados = dados if isinstance(dados, dict) else {}
        bloco_titular = dados.get("titular")
        # CD-5 (obra 0811): o aditivo feito antes da Q6 ainda traz o e-mail — o efeito o ignora
        # (nota e atividade abaixo), em vez de falhar a assinatura inteira com "O aditivo não muda
        # o campo".
        email_antigo = None
        if isinstance(bloco_titular, dict) and CAMPO_EMAIL_ANTIGO in bloco_titular:
            bloco_titular = dict(bloco_titular)
            email_antigo = bloco_titular.pop(CAMPO_EMAIL_ANTIGO)
        titular = self._gz_aditivo_valores(bloco_titular, CAMPOS_TITULAR_ADITIVO)
        familia = self.browse()._gz_vinculos_familia(vinculo.paciente_id, vinculo.convenio_id) \
            .sudo()
        dependentes = []
        for chave, valores in (dados.get("dependentes") or {}).items():
            dependente = familia.filtered(lambda v, c=str(chave): str(v.id) == c)
            if not dependente:
                raise UserError(_("O aditivo cita um dependente que não está ativo nesta família."))
            dependentes.append((dependente, self._gz_aditivo_valores(
                valores, CAMPOS_DEPENDENTE_ADITIVO)))
        troca = vinculo._gz_aditivo_conferir_uc(dados.get("uc")) if dados.get("uc") else None
        if not titular and not any(valores for _d, valores in dependentes) and not troca \
                and email_antigo is None:
            raise UserError(_("O aditivo não muda nada no cadastro."))
        # O3B (onda 3, C10): o antes/depois de cada campo, lido ANTES de gravar, vai para o evento
        # (`gz_mudancas`) — a base da trava cumulativa de identidade do Tempo 3.
        alvos = [(vinculo.paciente_id, titular)] + [
            (dependente.paciente_id, valores) for dependente, valores in dependentes if valores]
        antes = [(pessoa, {campo: _valor_json(pessoa, campo) for campo in valores})
                 for pessoa, valores in alvos if valores]
        # O3T3B (onda 3, C10): a trava CUMULATIVA de identidade, de novo na assinatura — o que este
        # aditivo muda em cada dependente, somado ao que mudou nos últimos 12 meses (o histórico
        # dos eventos), não pode ser dois de nome/nascimento/CPF completo: "Trocar por outra pessoa".
        # Antes de gravar qualquer coisa.
        for dependente, valores in dependentes:
            if valores:
                vinculo._gz_conferir_correcao_dependente(dependente, valores)
        # a gravação de sistema do aditivo: a ficha (`identidade_associado.py`) não registra de novo
        # (o evento "aditivo" abaixo já leva o antes/depois)
        sistema = {"gz_aditivo": MARCA}
        if titular:
            vinculo.paciente_id.with_context(**sistema).write(titular)
        for dependente, valores in dependentes:
            if valores:
                dependente.paciente_id.with_context(**sistema).write(valores)
        mudancas = [{"paciente_id": pessoa.id, "campo": campo, "antes": valor,
                     "depois": _valor_json(pessoa, campo)}
                    for pessoa, valores in antes for campo, valor in valores.items()]
        mudancas = [m for m in mudancas if m["antes"] != m["depois"]]
        rotulos = [str(r) for r in (dados.get("rotulos") or []) if r][:30]
        email_ignorado = email_antigo is not None and vinculo._gz_aditivo_email_muda(email_antigo)
        if email_antigo is not None:
            rotulos = [r for r in rotulos if r.lower() != "e-mail"]
            if email_ignorado:
                rotulos.append(_("e-mail não aplicado (só pelo Atualizar contato)"))
        if troca:
            vinculo._gz_aditivo_trocar_uc(*troca)
            mudancas.append({"paciente_id": vinculo.paciente_id.id, "campo": "uc",
                             "antes": troca[0], "depois": troca[1]})
            rotulos = [r for r in rotulos if r.lower() != "uc"] + [
                _("UC %(de)s → %(para)s") % {"de": troca[0], "para": troca[1]}]
        resumo = "; ".join(rotulos) or _("dados do cadastro")
        vinculo._gz_evento("aditivo", motivo=("%s — %s" % (evidencia, resumo) if evidencia
                                              else resumo)[:500],
                           extra={"gz_mudancas": mudancas})
        vinculo.paciente_id.with_context(gz_registro_clinico=True).message_post(
            body=Markup(_("📝 <b>Aditivo ao contrato</b> (%(e)s): %(r)s. Plano, permanência e "
                          "multa não mudam.")) % {"e": evidencia or "-", "r": resumo},
            subtype_xmlid="mail.mt_note")
        if email_ignorado:
            vinculo._gz_aditivo_avisar_email(email_antigo, evidencia)
        return True

    # ── CD-5: o e-mail de um aditivo antigo (obra 0811) ──────────────────
    def _gz_aditivo_email_muda(self, email):
        """O e-mail que o aditivo antigo traz é OUTRO, e não o do cadastro? (Minúsculo e sem
        espaços, como a trava do contato compara; vazio = o "Não tem e-mail" do Editar, que
        tirava o e-mail do cadastro.)"""
        self.ensure_one()

        def normal(valor):
            return "".join(str(valor or "").split()).lower()
        return normal(email) != normal(self.sudo().paciente_id.email)

    def _gz_aditivo_avisar_email(self, email, evidencia):
        """CD-5: o aditivo antigo foi assinado com um e-mail novo que NÃO foi gravado. Nota na
        ficha do titular e atividade "Chame para o Atualizar contato" (o e-mail pedido entra nas
        duas: é o contato NOVO, não o antigo — CD-2)."""
        self.ensure_one()
        vinculo = self.sudo()
        if email:
            pedido = _("O aditivo pedia trocar o e-mail do cadastro para %s.") % email
        else:
            pedido = _("O aditivo pedia tirar o e-mail do cadastro.")
        regra = _("O e-mail não mudou: ele só muda pelo \"Atualizar contato\", com a pessoa na "
                  "recepção e código no e-mail novo.")
        vinculo.paciente_id.with_context(gz_registro_clinico=True).message_post(
            body=Markup("<p>✉️ <b>%s</b> (%s) %s %s</p>") % (
                _("E-mail do aditivo não aplicado"), evidencia or "-", pedido, regra),
            subtype_xmlid="mail.mt_note")
        # a quem a unidade manda as tarefas (o gancho do núcleo, que a adesão estende com os
        # responsáveis configurados) — os mesmos que recebem o falecimento a confirmar
        unidade = vinculo.convenio_id.convenio_company_id
        responsaveis = unidade._gz_contato_responsaveis() if unidade \
            else self.env.ref("base.user_admin")
        for responsavel in responsaveis:
            vinculo.paciente_id.activity_schedule(
                TIPO_GESTOR, user_id=responsavel.id,
                summary=_("Chame para o Atualizar contato"),
                note=_("%(pedido)s %(regra)s Chame o titular à recepção, se ele ainda quiser "
                       "trocar o e-mail.") % {"pedido": pedido, "regra": regra})

    # ── troca de UC (FR4) ────────────────────────────────────────────────
    @api.private
    def gz_uc_em_outra_familia(self, numero, qualquer_convenio=False):
        """Os titulares de OUTRA família com a UC `numero` NO CONVÊNIO deste titular: ativos ou
        aguardando a aprovação do autoatendimento (o pedido que já ocupa a UC).

        Onda 1 (P1, D11 do dono, 24/11/2026): a leitura é a do núcleo
        (`vinculo_uc_titular._gz_uc_ocupantes`, pela chave da UC — os dígitos sem os zeros à
        esquerda), a mesma do índice "um titular por UC". `qualquer_convenio` (R4-B1) ficou sem
        efeito: em OUTRO convênio a UC só ALERTA (`gz_uc_alerta`), porque os mesmos dígitos em duas
        cooperativas podem ser contas de luz diferentes. Nenhum dado sai daqui além dos ids."""
        self.ensure_one()
        vinculo = self.sudo()
        if not vinculo.convenio_id:
            return self.browse()
        return self._gz_uc_ocupantes(vinculo.convenio_id, numero, paciente=vinculo.paciente_id,
                                     incluir_aguardando=True)

    def _gz_aditivo_conferir_uc(self, bloco):
        """(de, para) da troca de UC do aditivo, conferida AGORA (na assinatura e no efeito):
        `de` ainda é a UC do contrato, `para` tem dígitos, é outra e não é de outra família."""
        self.ensure_one()
        vinculo = self.sudo()
        if not isinstance(bloco, dict) or set(bloco) - {"de", "para"}:
            raise UserError(_("O aditivo de troca de UC está incompleto."))
        de = " ".join(str(bloco.get("de") or "").split())
        para = " ".join(str(bloco.get("para") or "").split())
        digitos = so_digitos(para)
        if not UC_MINIMO <= len(digitos) <= UC_MAXIMO:
            raise UserError(_("A UC nova precisa ter de %(a)s a %(b)s números.")
                            % {"a": UC_MINIMO, "b": UC_MAXIMO})
        atual = vinculo.uc_id.numero or vinculo.numero_identificacao or ""
        if so_digitos(atual) != so_digitos(de):
            raise UserError(_("A UC do contrato mudou desde que este aditivo foi feito (era "
                              "%(de)s, agora é %(atual)s). Faça um aditivo novo.")
                            % {"de": de or "-", "atual": atual or "-"})
        if digitos == so_digitos(de):
            raise UserError(_("A UC nova é igual à de hoje."))
        if vinculo.gz_uc_em_outra_familia(para):
            # P1/D11 (onda 1): no MESMO convênio, sem dizer de quem é; em outro, só o alerta
            raise UserError(_("Esta UC já tem um titular ativo. Se a pessoa anterior se mudou (casa "
                              "alugada, por exemplo), ela precisa cancelar o contrato dela para "
                              "liberar a UC para um novo titular. Fale com o gestor."))
        return de, para

    def _gz_aditivo_trocar_uc(self, de, para):
        """Passa a família inteira para a UC nova (caminho de gravação de sistema: sem multa, sem
        evento de saída/entrada, sem readesão; adesão e início do contrato iguais)."""
        self.ensure_one()
        vinculo = self.sudo()
        familia = vinculo | vinculo.browse()._gz_vinculos_familia(
            vinculo.paciente_id, vinculo.convenio_id, incluir_pendentes=True).sudo()
        self._gz_travar_linhas(familia)
        uc = self.env["gz.clinica.uc"].sudo().gz_localizar(para, vinculo.convenio_id)
        familia.with_context(gz_transferencia=MARCA).write(
            {"numero_identificacao": uc.numero or para, "uc_id": uc.id or False})
        return familia

    @api.private
    def _gz_travar_linhas(self, vinculos):
        """As linhas `vinculos` ficam com esta transação (`FOR NO KEY UPDATE`): a remessa da
        cooperativa, a outra recepcionista ou outra troca esperam; passados
        `ESPERA_TRAVA_FAMILIA`, desiste sem gravar nada (o Odoo devolve a mensagem de
        concorrência). Onda 3 (T1-A): extraída da troca de UC para a alteração do contrato
        (`_gz_aplicar_alteracao`) usar a mesma trava."""
        if not vinculos:
            return
        cr = self.env.cr
        cr.execute("SET LOCAL lock_timeout = %s", (ESPERA_TRAVA_FAMILIA,))
        cr.execute("SELECT id FROM gz_clinica_paciente_convenio WHERE id IN %s FOR NO KEY UPDATE",
                   (tuple(vinculos.ids),), log_exceptions=False)
        cr.execute("SET LOCAL lock_timeout = DEFAULT")
        vinculos.invalidate_recordset()
