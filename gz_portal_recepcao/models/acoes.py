# -*- coding: utf-8 -*-
"""Os atos que GRAVAM na Gestão de Contratos (R2) — todos depois da porta (`controllers/area.py`),
em `sudo` e com a unidade escolhida (`gz.recepcao.porta._gz_ambiente`: `allowed_company_ids` =
a unidade, D-R5). **Chama, não copia** (guia §3, item 1): cada ato chama a função que a equipe já usa
no Odoo — `action_aprovar`, o assistente "Pedir documento", o assistente "Recusar/Encerrar",
`_gz_encerrar`, `_gz_reenviar_assinatura`, `_gz_docs_link_agora`, `gz_capturar_foto` (gancho H1),
`action_gz_aviso_resolvido`, `_gz_aviso_falhou_limpar` — e o autor no chatter continua sendo a
recepcionista (o `sudo` não troca o usuário).

**Concorrência desde o início** (lições FN5/FN7; guia §3, item 8), em `_gz_fazer`:

1. o pedido é TRAVADO logo no começo (`_gz_travar_para_o_fato`: `FOR NO KEY UPDATE`, até 5 s): se
   a rotina da fila (ou outra recepcionista) gravou o pedido depois do início desta requisição, a
   recusa vem aqui, antes de qualquer gravação, e o Odoo repete a requisição inteira;
2. o **código de ato** (`gz.recepcao.ato`) é gravado na mesma transação: o duplo clique ou a rede
   repetindo o POST não refazem o ato (a repetição responde "feito");
3. o ato inteiro corre num savepoint: a recusa de uma regra (UserError) não deixa nada pela metade;
4. as mensagens ao associado saem SÓ pela fila (`_gz_avisar` das funções chamadas);
5. a rota grava tudo antes de a sessão ir para o disco (o `flush` da porta, padrão FN7).
"""
import base64
import hashlib
import json
import re
from datetime import timedelta

import pytz

from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError

from odoo.addons.gz_clinica.models.gz_marcas import MARCA
from odoo.addons.gz_clinica.models.gestor_caixa import TIPO_GESTOR
from odoo.addons.gz_clinica_adesao.models.adesao import so_digitos
from odoo.addons.gz_clinica_adesao.models.higiene import primeiro_nome_seguro, sem_invisiveis, \
    texto_seguro
from odoo.addons.gz_clinica_adesao.models.mensagens import ESTADOS_ENVIO_ABERTOS, \
    gz_adesao_formatar
from odoo.addons.gz_contratos_clinica.models.termo_link import NOTA_MAX

from .adesao_campos import MARCA_CAPTURA
from .consultas import CHECKLIST, CHECKLIST_INCLUSAO, FOTOS_DA_AREA, ITEM_UC, RESULTADOS_LIGACAO, \
    ROTULOS_TENTATIVA

#: "Não aprovar" (protótipo): código, rótulo, a ação do assistente da equipe e o motivo que vai na
#: mensagem ao associado ("Motivo: …" do texto da unidade). M3 (duplicado) ENCERRA (a mensagem
#: "Pedido encerrado"); os outros RECUSAM ("Não aprovado"). M5: o texto é o da recepcionista.
MOTIVOS = (
    ("M1", "Conta de luz em nome de outra pessoa", "recusar",
     "A conta de luz precisa estar no nome de quem assina o convênio. Se a conta está no nome de "
     "outra pessoa da casa, ela pode ser a titular e incluir você como dependente."),
    ("M2", "Documento de outra pessoa", "recusar",
     "O documento enviado não é do titular do cadastro. Procure a recepção com o seu documento "
     "com foto."),
    ("M3", "Pedido duplicado (já existe outro)", "cancelar",
     "Encontramos outro pedido seu em andamento e vamos seguir com ele."),
    ("M4", "UC não pertence ao convênio", "recusar",
     "A unidade consumidora informada não é atendida pelo convênio escolhido. Fale com a recepção "
     "para ver a opção certa."),
    ("M5", "Outro motivo (escrever)", "recusar", ""),
)
MOTIVO_MINIMO = 10
MOTIVO_MAXIMO = 300
#: "Reenviar": o teto da Gestão de Contratos (D-R3: o mesmo da assinatura, 10 minutos)
REENVIO_MINUTOS = 10
TEXTO_SAIU = ("Este pedido não está mais para conferir: outra pessoa já resolveu, ou o associado "
              "mexeu nele. Volte para a lista.")
TEXTO_MUDOU = ("O pedido mudou desde que você abriu a conferência (o associado mandou algo novo, "
               "ou o sistema atualizou). Abra de novo e confira antes de aprovar.")
TEXTO_RECARREGAR = "Recarregue a página e tente de novo."
#: V4 (dono, 09/11 após 20:15): a UC redigitada no Aprovar (sem registro nem trava — a das "5 UCs
#: erradas em 24 h" da 0811a NÃO volta)
TEXTO_UC_DIGITE = "Digite os 4 últimos números da UC que você lê na conta de luz."
TEXTO_UC_ERRADA = ("Os 4 últimos números da UC que você digitou não batem com a UC do cadastro. "
                   "Confira na conta de luz; se não conferir, use \"Algo não confere…\".")
#: O8 (obra 0811; SEG Q-S5): quem preencheu não aprova quando o celular é compartilhado ou novo
O8_DIAS = 7
TEXTO_OUTRA_PESSOA = ("Você preencheu este contrato e %(m)s. Por segurança, outra pessoa da "
                      "recepção confere e aprova (ou o gestor, no Odoo).")
#: O8 (obra 0811, parte 2): quem mudou o contato do pedido no Corrigir (O7) também não aprova
TEXTO_CONTATO_CORRIGIDO = ("Você mudou o celular ou o e-mail deste pedido no Corrigir. Por "
                           "segurança, outra pessoa da recepção confere e aprova (ou o gestor, no "
                           "Odoo).")


def texto_do_erro(erro):
    """O texto de uma recusa da regra de negócio para a página da área: o mesmo texto que a equipe
    lê no Odoo. Tela interna da equipe: CPF, telefone e e-mail INTEIROS (dono: "não podemos mascarar
    nada no sistema"; V5, 10/11) — só links e tokens saem (`dados=False`, a política única de máscara)."""
    bruto = str(erro.args[0] if erro.args else erro)
    return texto_seguro(bruto, 600, dados=False) or "Não deu para fazer isto agora."


def frase(texto):
    """A observação como FRASE própria na mensagem (auditoria funcional do r2, baixo): a primeira
    letra maiúscula e o ponto final — "{faltam}. {observacao}" do texto da unidade."""
    texto = (texto or "").strip()
    if not texto:
        return ""
    texto = texto[0].upper() + texto[1:]
    return texto if texto[-1] in ".!?" else texto + "."


#: os valores das variáveis de link nunca entram na PRÉVIA (o token nasceria e seria gravado)
_LINK = re.compile(r"^link")


class GzRecepcaoAcao(models.AbstractModel):
    _name = "gz.recepcao.acao"
    _description = "Gestão de Contratos: os atos que gravam (só pelo servidor)"

    # ── o esqueleto de todo ato ─────────────────────────────────────────
    @api.model
    def _gz_fazer(self, ator, pedido, ato, codigo, funcao, campo=None):
        """Trava o pedido, grava o código de ato e roda `funcao()` num savepoint. Devolve
        {"ok", "repetido", "erro", ...o que `funcao` devolveu}."""
        Ato = self.env["gz.recepcao.ato"]
        if not Ato._gz_valido(codigo):
            return {"ok": False, "repetido": False, "erro": TEXTO_RECARREGAR}
        pedido._gz_travar_para_o_fato()
        pedido.invalidate_recordset()
        try:
            with self.env.cr.savepoint():
                if not Ato._gz_marcar(codigo, ato, pedido):
                    return {"ok": True, "repetido": True, "erro": ""}
                resultado = dict(funcao() or {})
                self.env["gz.recepcao.log"]._gz_registrar(
                    ato, empresa=ator.unidade, pedido=pedido,
                    campo=resultado.pop("campo", None) or campo)
        except AccessError:
            return {"ok": False, "repetido": False,
                    "erro": "Não deu para fazer isto neste pedido. Volte para a lista."}
        except (UserError, ValidationError) as erro:
            return {"ok": False, "repetido": False, "erro": texto_do_erro(erro)}
        return dict(resultado, ok=True, repetido=False, erro="")

    @api.model
    def _gz_nota(self, pedido, texto, comentario=False):
        """Uma linha no chatter do pedido, com a recepcionista como autora, nota interna, sem
        notificar ninguém (`_message_log`). `comentario`: conta como NOTA dela na gaveta."""
        return pedido._message_log(body=texto,
                                   message_type="comment" if comentario else "notification")

    # ── a versão vista ─────────────────────────────────────────────────
    @api.model
    def _gz_versao(self, pedido):
        """A impressão do que a conferência mostra: a ficha (dados, dependentes, alertas, fotos,
        situação), o conteúdo das fotos e os termos. Mudou qualquer coisa disso entre abrir e
        aprovar → outra versão."""
        ficha = self.env["gz.recepcao.consulta"]._gz_ficha(pedido)
        anexos = self.env["ir.attachment"].sudo().search_read(
            [("res_model", "=", pedido._name), ("res_id", "=", pedido.id),
             ("res_field", "in", list(FOTOS_DA_AREA))], ["res_field", "checksum"])
        termos = [(termo.id, termo.estado) for termo in pedido._gz_termos_todos()]
        bruto = json.dumps([pedido.id, ficha, sorted((a["res_field"], a["checksum"] or "")
                                                     for a in anexos), termos],
                           sort_keys=True, default=str)
        return hashlib.sha256(bruto.encode()).hexdigest()[:40]

    # ── aprovar ─────────────────────────────────────────────────────────
    @api.model
    def _gz_conferir_checklist(self, pedido, respostas):
        cadastro = pedido.tipo == "cadastro"
        # CLI-8: os fixos e, no fim, o aviso da idade de cada dependente (a mesma lista da ficha)
        itens = self.env["gz.recepcao.consulta"]._gz_itens_checklist(pedido)
        # V4 (dono, 09/11 após 20:15; como antes da obra, c0735d9): a UC se confere REDIGITANDO
        # os 4 últimos números lidos na conta de luz; os outros itens, Confere/Não
        for numero in range(1, len(itens) + 1):
            if cadastro and numero == ITEM_UC:
                continue
            if respostas.get("c%d" % numero) != "sim":
                raise UserError(self.env._(
                    "Marque \"Confere\" em todos os itens do checklist antes de aprovar. Algo não "
                    "confere? Use \"Algo não confere…\"."))
        if cadastro:
            digitado = so_digitos(respostas.get("uc4") if isinstance(respostas.get("uc4"), str)
                                  else "")
            if len(digitado) != 4:
                raise UserError(TEXTO_UC_DIGITE)
            if not self._gz_uc_confere(pedido, digitado):
                raise UserError(TEXTO_UC_ERRADA)
        return True

    @api.model
    def _gz_uc_confere(self, pedido, digitado):
        """Os 4 últimos números da UC que a recepção LÊ na conta batem com a UC digitada no
        cadastro? O erro nunca diz o número certo."""
        digitado = so_digitos(digitado if isinstance(digitado, str) else "")
        uc = so_digitos(pedido.sudo().t_uc or "")
        return len(digitado) == 4 and len(uc) >= 4 and digitado == uc[-4:]

    # ── obra 0811: o que barra o Aprovar antes da conferência ──────────
    @api.model
    def _gz_aprovar_barrado(self, pedido):
        """Por que o Aprovar deste pedido está parado ANTES de conferir (a ficha mostra o mesmo
        texto ao abrir), ou "": a aprovação por outra pessoa (O8)."""
        motivo = self._gz_quem_preencheu_nao_aprova(pedido)
        if motivo:
            return TEXTO_OUTRA_PESSOA % {"m": motivo}
        if self._gz_corrigiu_o_contato(pedido):
            return TEXTO_CONTATO_CORRIGIDO
        return ""

    @api.model
    def _gz_corrigiu_o_contato(self, pedido):
        """O8 (parte 2): esta recepcionista mudou o celular ou o e-mail deste pedido no Corrigir
        (O7)? Então outra pessoa aprova — senão uma pessoa só poria o próprio número e aprovaria."""
        from .correcao import ROTULOS_CONTATO
        rotulos = set(ROTULOS_CONTATO.values())
        return any(any(isinstance(m, dict) and m.get("quem") == "Titular"
                       and m.get("rotulo") in rotulos for m in (c.mudancas or []))
                   for c in pedido.sudo().gz_rc_correcao_ids.filtered(
                       lambda c: c.origem == "recepcao" and c.usuario_id == self.env.user))

    @api.model
    def _gz_quem_preencheu_nao_aprova(self, pedido):
        """O8 (obra 0811; SEG Q-S5): por que QUEM PREENCHEU este pedido na área não pode aprová-lo
        — o celular do pedido também está em outro cadastro, ou o contato do titular foi trocado há
        menos de 7 dias —, ou "". Outra recepcionista aprova; o gestor, no Odoo. Nos outros casos a
        mesma pessoa aprova e fica anotado (R2-M1)."""
        registro = pedido.sudo()
        if not registro.gz_rc_preenchido or registro.gz_rc_preenchido_por_id != self.env.user:
            return ""
        if self.env["gz.recepcao.contrato"]._gz_celular_compartilhado(registro):
            return self.env._("o celular dele também está em outro cadastro")
        if self._gz_contato_trocado_ha_pouco(registro):
            return self.env._("o celular ou o e-mail do titular foi trocado há menos de %s dias",
                              O8_DIAS)
        return ""

    @api.model
    def _gz_contato_trocado_ha_pouco(self, pedido):
        """O contato do titular deste pedido foi trocado há menos de `O8_DIAS` (O8)? A troca
        confirmada no registro do núcleo (`gz.clinica.contato.troca`: "Atualizar contato",
        aprovação, "Troca de celular confirmada") — e, de antes dele, a "Troca de celular
        confirmada" de um pedido (`troca_confirmada_em`)."""
        registro = pedido.sudo()
        pessoas = registro.titular_id | registro.cadastro_existente_id
        if not pessoas:
            return False
        limite = fields.Datetime.now() - timedelta(days=O8_DIAS)
        if self.env["gz.clinica.contato.troca"].sudo().search_count(
                [("partner_id", "in", pessoas.ids), ("estado", "=", "confirmada"),
                 ("confirmada_em", ">=", limite)], limit=1):
            return True
        return bool(self.env["gz.clinica.adesao"].sudo().search_count(
            [("titular_id", "in", pessoas.ids), ("troca_confirmada_em", ">=", limite)], limit=1))

    @api.model
    def _gz_aprovar(self, ator, pedido, versao, respostas, codigo):
        Consulta = self.env["gz.recepcao.consulta"]

        def fazer():
            if not pedido.filtered_domain(Consulta._gz_dominio_aba(ator.unidade, "conferir")):
                raise UserError(TEXTO_SAIU)
            barrado = self._gz_aprovar_barrado(pedido)
            if barrado:
                raise UserError(barrado)
            if not isinstance(versao, str) or versao != self._gz_versao(pedido):
                raise UserError(TEXTO_MUDOU)
            self._gz_conferir_checklist(pedido, respostas)
            avisos_idade = Consulta._gz_avisos_idade(pedido)
            self._gz_conferir_uc_ao_aprovar(pedido)
            # FR15: o assinado sem foto agora está no "Para conferir" — a foto que a equipe PEDIU
            # de novo (e ainda não chegou) também barra a aprovação, com o que fazer
            faltam = self.env["gz.recepcao.consulta"]._gz_faltam_fotos_texto(pedido)
            if faltam:
                raise UserError(self.env._(
                    "Ainda falta: %(f)s. Suba a foto nos botões \"Enviar …\" da ficha (ou peça ao "
                    "associado em \"Algo não confere…\" › \"Pedir nova foto\") e aprove depois.",
                    f=", ".join(faltam)))
            # 2611a (ENG-05): desistência registrada e ainda aberta barra o Aprovar (a outra
            # recepcionista não aprova o que o associado pediu para não seguir)
            desistencia = self._gz_desistencia_aberta(pedido)
            if desistencia:
                raise UserError(self.env._(
                    "O associado pediu para não seguir (%(n)s, registrado por %(u)s). Não aprove: "
                    "o gestor encerra o pedido. Se ele mudou de ideia, registre em \"Manteve o "
                    "contrato\" antes.", n=desistencia.name, u=desistencia.usuario_nome or ""))
            # 2611a (ENG-06): pela área, quem entra na família entra com um termo ASSINADO (o
            # backend ainda aceita a clínica com o termo automático desligado; a recepção, não)
            assinados = pedido._gz_termos().filtered(lambda c: c.estado == "assinado")
            if not assinados:
                raise UserError(self.env._(
                    "Este pedido não tem termo assinado. Use \"Reenviar o link\" (o termo novo vai "
                    "ao titular) ou, sem celular, o termo em papel; aprove depois da assinatura."))
            # ... e cada dependente que entra está num termo assinado (o mesmo critério de
            # `_gz_refazer_termos`): quem a recepção ligou depois da assinatura assina o dele
            cobertos = assinados.mapped("dependente_vinculo_ids")
            descobertos = pedido.sudo().dependente_ids.filtered(
                lambda l: l.situacao == "aguardando" and l.vinculo_id
                and l.vinculo_id not in cobertos)
            if descobertos:
                raise UserError(self.env._(
                    "%(n)s ainda não está em um termo assinado (entrou depois da assinatura). Use "
                    "\"Reenviar o link\" para o titular assinar o termo dele e aprove depois.",
                    n=", ".join(descobertos.mapped("nome"))))
            # 2611a (OD-03): o nome mudou (casamento, por exemplo) e a recepção conferiu o
            # documento — é o "É a mesma pessoa — aprovar" do Odoo, com a confirmação no histórico
            if respostas.get("mesma_pessoa") == "1" and pedido.gz_titular_divergente:
                pedido.with_context(gz_titular_confirmado=MARCA).action_aprovar()
            else:
                pedido.action_aprovar()
            pedido.write({"gz_rc_versao_aprovada": versao})
            if pedido.gz_rc_preenchido and pedido.gz_rc_preenchido_por_id == self.env.user:
                # R2-M1 (A9 continua): o dado fica pronto para o relatório semanal ao gestor (R4).
                pedido.write({"gz_rc_mesma_pessoa": True})
                self._gz_nota(pedido, self.env._(
                    "Contrato preenchido e aprovado pela mesma pessoa (%s) na Gestão de Contratos.",
                    self.env.user.name))
            itens = len(CHECKLIST if pedido.tipo == "cadastro" else CHECKLIST_INCLUSAO) \
                + len(avisos_idade)
            for aviso in avisos_idade:
                # CLI-8: o aviso da idade confirmado fica no histórico do pedido
                self._gz_nota(pedido, self.env._("Confirmado na conferência por %(u)s: %(a)s",
                                                 u=self.env.user.name, a=aviso))
            self._gz_nota(pedido, self.env._(
                "Conferido na Gestão de Contratos por %(u)s: os %(n)s itens do checklist conferem%(uc)s.",
                u=self.env.user.name, n=itens,
                uc=self.env._(" e a UC digitada confere com a conta") if pedido.tipo == "cadastro"
                else ""))
            # 2611a (decisão 5 do dono): o termo em papel não recebe mensagem — a recepção liga
            return {"nome": primeiro_nome_seguro(pedido.t_nome or pedido.titular_id.name),
                    "papel": bool(pedido.sudo().assinatura_papel)}
        return self._gz_fazer(ator, pedido, "aprovou", codigo, fazer)

    @api.model
    def _gz_desistencia_aberta(self, pedido):
        """O registro de desistência/cancelamento deste pedido que ninguém reverteu ("Manteve o
        contrato"), ou vazio (2611a, ENG-05)."""
        return self.env["gz.recepcao.desistencia"].sudo().search(
            [("pedido_id", "=", pedido.id), ("revertido_em", "=", False)], order="id desc",
            limit=1)

    # ── 2611a: resolver na ficha o que barrava o Aprovar ───────────────
    @api.model
    def _gz_linha_do_pedido(self, pedido, linha_id):
        linha = pedido.sudo().dependente_ids.filtered(lambda l: l.id == linha_id)
        if not linha or linha.situacao != "conferencia":
            raise UserError(self.env._(
                "Esta pessoa não está mais em \"Conferir na recepção\". Recarregue a página."))
        return linha

    @api.model
    def _gz_tirar_do_pedido(self, ator, pedido, linha_id, codigo):
        """"Tirar do pedido" (UX-01/OD-01): chama o botão da equipe (`action_gz_tirar_do_pedido`)."""
        def fazer():
            linha = self._gz_linha_do_pedido(pedido, linha_id)
            linha.action_gz_tirar_do_pedido()
            return {"campo": linha.nome}
        return self._gz_fazer(ator, pedido, "tirou_do_pedido", codigo, fazer)

    @api.model
    def _gz_usar_cadastro(self, ator, pedido, linha_id, conferiu, codigo):
        """"Usar o cadastro existente": a recepção conferiu o documento e liga o paciente (CPF)
        à família — o método dono (`action_gz_usar_cadastro_existente`) decide se pode."""
        def fazer():
            if conferiu != "1":
                raise UserError(self.env._(
                    "Marque que conferiu o documento (nome, nascimento e CPF batem) antes."))
            linha = self._gz_linha_do_pedido(pedido, linha_id)
            linha.action_gz_usar_cadastro_existente()
            return {"campo": linha.nome}
        return self._gz_fazer(ator, pedido, "usou_cadastro", codigo, fazer)

    @api.model
    def _gz_confirmar_troca(self, ator, pedido, conferiu, codigo):
        """"Troca de celular confirmada" (decisão 1 do dono, 02/11: a recepção confirma, com o
        documento conferido): chama o botão da equipe (`action_gz_confirmar_troca`)."""
        def fazer():
            if conferiu != "1":
                raise UserError(self.env._(
                    "Marque que conferiu o documento com foto do titular antes de confirmar."))
            pedido.action_gz_confirmar_troca()
            return {}
        return self._gz_fazer(ator, pedido, "confirmou_troca", codigo, fazer)

    @api.model
    def _gz_conferir_uc_ao_aprovar(self, pedido):
        """R4f (R4e-B1): o 4º caminho da regra do dono "só um titular por UC" — o pré-cadastro do
        SITE aprovado na área. A UC do pedido (pelos dígitos, como nas outras checagens) com titular
        ATIVO de outra pessoa, em qualquer convênio e unidade → recusa com o texto do aluguel."""
        if pedido.tipo != "cadastro":
            return
        from .editar import TEXTO_UC_OUTRA_FAMILIA
        uc = so_digitos(pedido.t_uc or "")
        if uc and self.env["gz.recepcao.editar"]._gz_uc_ocupada(
                uc, so_digitos(pedido.cpf or ""), so_titular=True,
                convenio=pedido.sudo().convenio_id):
            raise UserError(TEXTO_UC_OUTRA_FAMILIA)

    # ── pedir uma foto nova (não refaz o termo) ─────────────────────────
    @api.model
    def _gz_fotos_que_pode_pedir(self, pedido):
        """[(campo, rótulo)] das fotos que dá para pedir de novo neste pedido."""
        if pedido.tipo != "cadastro":
            return []
        rotulos = {"foto_conta": "Conta de luz", "foto_documento": "Documento com foto (frente)",
                   "foto_documento_verso": "Verso do RG", "foto_selfie": "Selfie"}
        campos = ["foto_conta", "foto_documento"]
        if pedido.tipo_documento == "rg":
            campos.append("foto_documento_verso")
        if pedido.gz_pedir_selfie:
            campos.append("foto_selfie")
        return [(campo, rotulos[campo]) for campo in campos]

    @api.model
    def _gz_pedir_foto(self, ator, pedido, campos, observacao, codigo):
        def fazer():
            possiveis = dict(self._gz_fotos_que_pode_pedir(pedido))
            pedidos = [campo for campo in campos if campo in possiveis]
            if not possiveis:
                raise UserError(self.env._("Este pedido não tem fotos para pedir de novo."))
            if not pedidos:
                raise UserError(self.env._("Escolha qual foto o associado precisa mandar de novo."))
            texto = frase(" ".join(sem_invisiveis(observacao or "").split())[:MOTIVO_MAXIMO])
            assistente = self.env["gz.clinica.adesao.pedir.documento"].sudo().create({
                "adesao_id": pedido.id, "conta": "foto_conta" in pedidos,
                "documento": "foto_documento" in pedidos,
                "verso": "foto_documento_verso" in pedidos, "selfie": "foto_selfie" in pedidos,
                "observacao": texto or False})
            assistente.action_enviar()
            return {"campo": ", ".join(possiveis[c] for c in pedidos)[:120]}
        return self._gz_fazer(ator, pedido, "pediu_foto", codigo, fazer)

    # ── não aprovar (M1–M5) ─────────────────────────────────────────────
    @api.model
    def _gz_motivo(self, codigo_motivo, texto):
        """(ação, motivo) do M1–M5; M5: o texto escrito (10 a 300 letras)."""
        achado = next((m for m in MOTIVOS if m[0] == codigo_motivo), None)
        if not achado:
            raise UserError(self.env._("Escolha o motivo."))
        if codigo_motivo == "M5":
            escrito = " ".join(sem_invisiveis(texto or "").split())
            if len(escrito) < MOTIVO_MINIMO:
                raise UserError(self.env._("Escreva o motivo (pelo menos 10 letras): é o que o "
                                           "associado vai ler."))
            return achado[2], escrito[:MOTIVO_MAXIMO]
        return achado[2], achado[3]

    @api.model
    def _gz_previa(self, pedido, momento, contexto):
        """O texto que o associado vai receber, montado com o texto DA UNIDADE (as variáveis de link
        viram "[link]": a prévia nunca cria token)."""
        configuracao = pedido._gz_empresa()._gz_adesao_mensagem(momento)
        if not configuracao["ativo"]:
            return ""
        valores = pedido._gz_mensagem_valores(momento, contexto)
        valores = {chave: ("[link]" if _LINK.match(chave) else valor)
                   for chave, valor in valores.items()}
        valores["validade_documentos"] = "[data]"
        return gz_adesao_formatar(configuracao["texto_whatsapp"] or "", valores)

    @api.model
    def _gz_nao_aprovar(self, ator, pedido, codigo_motivo, texto, codigo):
        def fazer():
            acao, motivo = self._gz_motivo(codigo_motivo, texto)
            self.env["gz.clinica.adesao.recusar"].sudo().create({
                "adesao_id": pedido.id, "motivo": motivo, "acao": acao, "avisar": True,
            }).action_recusar()
            return {"campo": codigo_motivo}
        return self._gz_fazer(ator, pedido, "nao_aprovou", codigo, fazer)

    # ── "Não fui eu" ───────────────────────────────────────────────────
    @api.model
    def _gz_nao_fui_eu(self, ator, pedido, codigo):
        """Bloqueia (encerra SEM mensagem nenhuma ao número do pedido, que pode ser de quem fez o
        cadastro indevido) e avisa o gestor por atividade. O termo já assinado não se cancela (é
        do gestor decidir)."""
        def fazer():
            usuario = self.env.user
            motivo = self.env._(
                "Bloqueado na Gestão de Contratos por %s: o associado diz que não fez este pedido "
                "(\"Não fui eu\").", usuario.name)
            assinados = pedido._gz_termos_todos().filtered(lambda t: t.estado == "assinado")
            pedido._gz_encerrar(motivo, momento="cancelado", avisar=False)
            pedido.write({"gz_rc_suspeita_em": fields.Datetime.now(),
                          "gz_rc_suspeita_por_id": usuario.id})
            # R2-B2: o que JÁ estava na fila para o número do pedido também não sai (a cópia do
            # termo inclusive); a fila recusa qualquer envio novo (`correcao.py`).
            for envio in pedido.envio_ids.filtered(
                    lambda e: e.destinatario == "solicitante" and e.estado in ESTADOS_ENVIO_ABERTOS):
                envio._gz_descartar(self.env._("bloqueado pela recepção (\"Não fui eu\")"))
            nota = self.env._(
                "%(u)s registrou na Gestão de Contratos que o associado diz não ter feito o pedido "
                "%(p)s. O pedido foi bloqueado e NENHUMA mensagem automática foi ao número do "
                "pedido. Fale com o associado só pelo telefone do cadastro antigo ou pessoalmente.",
                u=usuario.name, p=pedido.name)
            if assinados:
                nota += " " + self.env._(
                    "Há termo assinado (%s): ele não se cancela sozinho — decida com o associado "
                    "(cancelamento é presencial).", ", ".join(assinados.mapped("name")))
            for responsavel in pedido._gz_empresa()._gz_adesao_responsaveis():
                pedido.activity_schedule(
                    TIPO_GESTOR, summary=self.env._(
                        "\"Não fui eu\": pedido %s bloqueado pela recepção", pedido.name),
                    note=nota, user_id=responsavel.id)
            return {}
        return self._gz_fazer(ator, pedido, "nao_fui_eu", codigo, fazer)

    # ── reenviar o link (Esperando) ─────────────────────────────────────
    @api.model
    def _gz_tipo_reenvio(self, pedido):
        """ "assinatura" (termo a assinar, recusado ou vencido), "documentos", "devolvido" (R3: o
        link para o associado corrigir) ou False. FR9: o pedido do termo em papel não tem link."""
        if pedido.sudo().assinatura_papel:
            return False
        # 2611a (OD-04): o termo que não saiu também é "assinatura" (o Reenviar gera o novo)
        if pedido.termo_alerta or pedido._gz_termo_com_problema()[1] \
                or pedido._gz_termo_para_assinar() or pedido._gz_termos_que_nao_sairam():
            return "assinatura"
        if pedido.gz_rc_devolvido_em:
            return "devolvido"
        if pedido.tipo == "cadastro" and pedido._gz_fotos_faltando():
            return "documentos"
        return False

    @api.model
    def _gz_reenviar(self, ator, pedido, codigo):
        # FW1: o "Reenviar" da recepcionista é envio MANUAL — sai também no modo restrito do
        # WhatsApp. A marca é ARGUMENTO do servidor (`manual=True`), só no envio pedido.

        def fazer():
            return self._gz_reenviar_agora(pedido)
        return self._gz_fazer(ator, pedido, "reenviou", codigo, fazer)

    @api.model
    def _gz_liberar_codigo(self, ator, pedido, codigo):
        """28/10/2026 (dono): "Liberar novo código" — o associado atingiu o limite de códigos e
        está pedindo ajuda; a recepção libera na hora (registrado)."""
        def fazer():
            if pedido.sudo().estado not in ("aguardando_assinatura", "pendente"):
                raise UserError(self.env._("Este pedido não está mais em andamento."))
            pedido._gz_liberar_codigos(self.env._("liberado pela recepção (%s)",
                                                  self.env.user.name))
            return {}
        return self._gz_fazer(ator, pedido, "liberou_codigo", codigo, fazer)

    @api.model
    def _gz_reenviar_agora(self, pedido):
        """O reenvio em si (FR8: também do "Atendeu e fechamos" da tela Ligar). UserError quando
        não sai (teto de 10 minutos, sem celular, mensagem desligada na unidade)."""
        # obra 0811 (item 13; ENG-CONTATO §2.10, PRD H4): o número marcado como errado não recebe
        # mais nada deste pedido — antes de tudo (o destino já sai vazio para ele)
        if pedido._gz_numero_bloqueado():
            raise UserError(self.env._(
                "Este número foi marcado como errado. Atualize o contato antes de reenviar."))
        Log = self.env["gz.recepcao.log"].sudo()
        limite = fields.Datetime.subtract(fields.Datetime.now(), minutes=REENVIO_MINUTOS)
        if Log.search_count([("pedido_id", "=", pedido.id), ("ato", "=", "reenviou"),
                             ("data", ">=", limite)]) or (
                pedido.reenvio_assinatura_em and pedido.reenvio_assinatura_em >= limite):
            raise UserError(self.env._(
                "O link deste pedido foi reenviado há menos de %s minutos. Espere um pouco e "
                "confira com o associado se chegou.", REENVIO_MINUTOS))
        if not pedido._gz_destino_whatsapp():
            raise UserError(self.env._("Este pedido não tem celular: ligue para o associado."))
        tipo = self._gz_tipo_reenvio(pedido)
        agora = fields.Datetime.to_string(fields.Datetime.now())
        self.env.cr.execute("SELECT COALESCE(MAX(id), 0) FROM gz_clinica_adesao_envio")
        ultimo = self.env.cr.fetchone()[0]
        if tipo == "assinatura":
            pedido._gz_reenviar_assinatura(manual=True)
            rotulo = self.env._("o link para assinar")
        elif tipo == "devolvido":
            pedido._gz_avisar("devolvido", chave="devolvido:reenvio:%s" % agora,
                              contexto={"motivo": pedido.gz_rc_devolvido_motivo or ""},
                              imediato=True, manual=True)
            rotulo = self.env._("o link para corrigir o pedido")
        elif tipo == "documentos":
            # Auditoria funcional do r2 (M): o reenvio usava a MESMA chave da mensagem que já
            # tinha saído ("Enviar depois") e a fila não criava outra — nada saía. Agora, uma
            # chave por reenvio.
            faltam = pedido._gz_fotos_faltando() or pedido._gz_docs_pedidos_lista()
            pedido._gz_avisar("documentos_faltam", chave="documentos_faltam:reenvio:%s" % agora,
                              contexto={"pedidos": faltam}, imediato=True, manual=True)
            rotulo = self.env._("o link para mandar as fotos")
        else:
            raise UserError(self.env._("Não há link para reenviar neste pedido agora."))
        # Só é "reenviado" (e só conta na trava de 10 minutos) se uma mensagem NOVA nasceu na
        # fila para o associado — desligada na unidade, nada nasce: a recusa desfaz tudo.
        if not self.env["gz.clinica.adesao.envio"].sudo().search_count([
                ("adesao_id", "=", pedido.id), ("id", ">", ultimo),
                ("destinatario", "=", "solicitante"),
                ("estado", "in", list(ESTADOS_ENVIO_ABERTOS))], limit=1):
            raise UserError(self.env._(
                "A mensagem com o link não saiu: ela está desligada nesta unidade (ou o pedido "
                "não tem celular com WhatsApp). Ligue para o associado ou resolva no balcão."))
        self._gz_nota(pedido, self.env._("%(u)s reenviou pela Gestão de Contratos %(o)s (pela "
                                         "fila do WhatsApp).", u=self.env.user.name, o=rotulo))
        return {"campo": tipo}

    # ── capturar no balcão (gancho H1) ─────────────────────────────────
    @api.model
    def _gz_capturar(self, ator, pedido, campo, bruto, codigo):
        def fazer():
            if campo not in FOTOS_DA_AREA:
                raise UserError(self.env._("Escolha qual foto vai tirar."))
            if not bruto:
                raise UserError(self.env._("A foto não chegou. Tire a foto de novo."))
            dado = base64.b64encode(bruto).decode()
            pedido.with_context(**{MARCA_CAPTURA: MARCA}).gz_capturar_foto(campo, dado)
            return {"campo": campo}
        return self._gz_fazer(ator, pedido, "capturou", codigo, fazer)

    # ── ligar (FR8: a tela "Ligar" única e os resultados) ──────────────
    @api.model
    def _gz_ligacao(self, ator, pedido, resultado, codigo, reenviar=None, motivo=None,
                    texto=None):
        """O resultado da ligação de um PEDIDO (mensagem não entregue ou atrasado do "Esperando").

        * fechou: resolve a mensagem não entregue; com `reenviar="sim"`, reenvia o link (se não
          sair, a ligação fica registrada e o aviso diz por quê); sai de "Ligar" por hoje;
        * declinou: ENCERRA o pedido com o motivo (o mesmo `_gz_encerrar` da equipe, sem mensagem
          ao associado: ele acabou de dizer não ao telefone); o CRM fica perdido pelo fluxo de
          sempre;
        * não atendeu / caixa postal / número errado: sai de "Ligar" até amanhã. O número errado
          (obra 0811, item 13) fica BLOQUEADO — nada mais sai para ele até o contato mudar
          (`_gz_marcar_numero_errado`); o "Desfazer" solta (`_gz_desfazer_numero_errado`)."""
        from .fr8 import DECLINIO_TEXTO_MAX, MOTIVO_ROTULO_MAX
        Consulta = self.env["gz.recepcao.consulta"]
        rotulos = dict(RESULTADOS_LIGACAO)
        unidade = ator.unidade

        def fazer():
            if resultado not in rotulos:
                raise UserError(self.env._("Escolha como foi a ligação."))
            if not Consulta._gz_pode_ligar(unidade, pedido):
                raise UserError(self.env._("Este pedido já saiu da lista de ligações."))
            usuario = self.env.user
            contexto = Consulta._gz_contexto_ligacao(unidade, pedido)
            amanha = unidade._gz_hoje() + timedelta(days=1)
            campo = "%s:%s" % (contexto, resultado)
            extra = {}
            if resultado == "fechou":
                if pedido.aviso_falhou:
                    pedido.action_gz_aviso_resolvido()
                pedido.write({"gz_rc_ligar_depois": amanha})
                nota = self.env._("Ligação registrada por %s: atendeu e fechamos o contrato.",
                                  usuario.name)
                self._gz_nota(pedido, nota, comentario=True)
                if reenviar == "sim":
                    try:
                        with self.env.cr.savepoint():
                            self._gz_reenviar_agora(pedido)
                            self.env["gz.recepcao.log"]._gz_registrar(
                                "reenviou", empresa=unidade, pedido=pedido, campo="ligacao")
                        extra["reenvio"] = "ok"
                    except UserError as erro:
                        extra["reenvio"] = texto_do_erro(erro)
                return dict(extra, campo=campo)
            if resultado == "declinou":
                opcoes = unidade._gz_rc_motivos_declinio()
                indice = int(motivo) if isinstance(motivo, str) and motivo.isdigit() \
                    and len(motivo) < 3 else -1
                if not 0 <= indice < len(opcoes):
                    raise UserError(self.env._("Escolha o motivo."))
                escolhido = opcoes[indice]
                livre = " ".join(sem_invisiveis(texto if isinstance(texto, str) else "").split())
                livre = livre[:DECLINIO_TEXTO_MAX]
                razao = self.env._("Declinou do contrato na ligação: %s", escolhido) + (
                    " — %s" % livre if livre else "")
                pedido._gz_encerrar(razao, momento="cancelado", avisar=False)
                self._gz_nota(pedido, self.env._("Ligação registrada por %(u)s: %(r)s.",
                                                 u=usuario.name, r=razao), comentario=True)
                return {"campo": "%s:%s" % (campo, escolhido[:MOTIVO_ROTULO_MAX])}
            # não atendeu (e caixa postal, número errado): tenta de novo amanhã
            if resultado == "numero_errado":
                if pedido.aviso_falhou:
                    pedido._gz_aviso_falhou_limpar(self.env._(
                        "número errado, registrado na Gestão de Contratos por %s", usuario.name))
                # obra 0811 (item 13; ENG-CONTATO §2.10): o número fica BLOQUEADO para este
                # pedido (e os outros da pessoa) — links e códigos que foram a ele caem e nada
                # mais sai para ele até o contato mudar (`gz_clinica_adesao`)
                if pedido._gz_destino_whatsapp_bruto():
                    pedido._gz_marcar_numero_errado(usuario)
                nota = self.env._(
                    "Ligação registrada por %s: número errado. Nada mais vai para este número "
                    "neste pedido. Para seguir, atualize o contato.", usuario.name)
            else:
                nota = self.env._("Ligação registrada por %(u)s: %(r)s. Nova tentativa amanhã.",
                                  u=usuario.name, r=ROTULOS_TENTATIVA[resultado])
            pedido.write({"gz_rc_ligar_depois": amanha})
            self._gz_nota(pedido, nota, comentario=True)
            return {"campo": campo}
        return self._gz_fazer(ator, pedido, "ligou", codigo, fazer)

    @api.model
    def _gz_pode_desfazer_numero_errado(self, pedido):
        """O "Desfazer" é o "desfaz o meu toque errado" (PRD padrão 10; ruling da revisão da parte
        2): só QUEM marcou, e só no MESMO DIA local da unidade. Fora disso, o número continua
        bloqueado: "Atualizar contato" ou o gestor."""
        registro = pedido.sudo()
        if not registro.numero_errado_chave or registro.numero_errado_por_id != self.env.user \
                or not registro.numero_errado_em:
            return False
        unidade = registro._gz_empresa()
        dia = fields.Datetime.to_datetime(registro.numero_errado_em).replace(
            tzinfo=pytz.UTC).astimezone(unidade._gz_fuso()).date()
        return dia == unidade._gz_hoje()

    @api.model
    def _gz_desfazer_numero_errado(self, ator, pedido, codigo):
        """O "Desfazer" do "Número errado" (PRD §5-H1, padrão 10): a marca sai; os links e códigos
        que caíram continuam caídos (o reenvio gera outros). Só quem marcou, no mesmo dia."""
        def fazer():
            if not pedido.sudo().numero_errado_chave:
                raise UserError(self.env._("Este pedido não tem número marcado como errado."))
            if not self._gz_pode_desfazer_numero_errado(pedido):
                raise UserError(self.env._(
                    "Só quem marcou o número como errado desfaz, e só no mesmo dia. Para seguir, "
                    "atualize o contato com a pessoa (ou registre para o gestor)."))
            pedido._gz_desfazer_numero_errado(self.env.user)
            return {}
        return self._gz_fazer(ator, pedido, "desfez_numero_errado", codigo, fazer)

    # ── nota na gaveta ─────────────────────────────────────────────────
    @api.model
    def _gz_anotar(self, ator, pedido, texto, codigo):
        def fazer():
            limpo = sem_invisiveis(texto if isinstance(texto, str) else "").strip()
            if not limpo:
                raise UserError(self.env._("Escreva a nota."))
            if len(limpo) > NOTA_MAX:
                raise UserError(self.env._("A nota passou de %s letras. Resuma.", NOTA_MAX))
            self._gz_nota(pedido, limpo, comentario=True)
            return {}
        return self._gz_fazer(ator, pedido, "anotou", codigo, fazer)

    # ── leituras com registro (sem trava: não gravam o pedido) ──────────
    @api.model
    def _gz_whatsapp(self, ator, pedido, sem_texto=False):
        """(url do wa.me, "") ou (False, motivo). O número NUNCA vai para a página: só no
        redirecionamento da rota, que registra o clique. `sem_texto` (27/10/2026, dono — o
        telefone dos Concluídos): só abre a conversa, sem a mensagem pronta."""
        numero, motivo = pedido._gz_parado_numero()
        if not numero:
            return False, motivo
        if sem_texto:
            self.env["gz.recepcao.log"]._gz_registrar("whatsapp", empresa=ator.unidade,
                                                      pedido=pedido)
            return "https://wa.me/%s" % numero, ""
        from urllib.parse import quote
        texto = ator.unidade._gz_rc_whatsapp(
            primeiro_nome_seguro(pedido.t_nome or pedido.titular_id.name), pedido.name)
        self.env["gz.recepcao.log"]._gz_registrar("whatsapp", empresa=ator.unidade, pedido=pedido)
        return "https://wa.me/%s?text=%s" % (numero, quote(texto, safe="")), ""

    @api.model
    def _gz_telefone(self, ator, pedido):
        """O número para LIGAR (a tela Ligar), só depois do clique e registrado."""
        return self._gz_telefone_de(ator, pedido._gz_destino_whatsapp() or "", pedido)

    @api.model
    def _gz_contrato_pdf(self, ator, pedido):
        """(bytes, nome) do termo ASSINADO mais recente (a 2ª via), na trilha do gz_sign e no
        registro da área; ou (False, False)."""
        termo = self.env["gz.recepcao.consulta"]._gz_termo_assinado(pedido)
        if not termo:
            return False, False
        assinatura = termo.request_id
        from odoo.http import request
        ip = (request.httprequest.remote_addr or "") if request else ""
        if termo.sudo().assinatura_meio == "papel":
            # FR9: o termo em papel não tem trilha no gz_sign — a nota fica no termo.
            termo.sudo().message_post(body=self.env._(
                "Gestão de Contratos: 2ª via (termo em papel) do pedido %(p)s, por %(u)s "
                "(recepção)", p=pedido.name, u=self.env.user.name), subtype_xmlid="mail.mt_note")
        else:
            assinatura._gz_log("baixado", ip=ip, notas=self.env._(
                "Gestão de Contratos: 2ª via do pedido %(p)s, por %(u)s (recepção)",
                p=pedido.name, u=self.env.user.name))
        self.env["gz.recepcao.log"]._gz_registrar("baixou_contrato", empresa=ator.unidade,
                                                  pedido=pedido, campo=termo.name or "")
        final = termo._gz_documento_final()
        nome = (final.get("nome") or "%s-assinado.pdf" % (termo.name or "contrato")).replace("/", "-")
        return base64.b64decode(final["conteudo"]), nome
