# -*- coding: utf-8 -*-
"""Obra 0811 — "Registrar para o gestor" (item 16a; BUG-06; Q7; PRD §5-C, PRD-8; O3/O4; CD-9).

Hoje a área diz "fale com o gestor" e nada fica registrado: só o "Não fui eu" deixa tarefa, presa a
um pedido. Aqui nasce o REGISTRO com protocolo — `GES/2026/00123`, a sequência
`gz.clinica.registro.gestor` (o molde de `AUT/` e `CANC/`):

* os motivos fixos (C3; sete desde a obra 0512) e a frase do que a pessoa pediu (até 200 letras; obrigatória só em
  "Outro"); a frase vai escapada para a tarefa e o histórico (SEG-9), nunca para a mensagem;
* a tarefa vai aos RESPONSÁVEIS da unidade (`gz_adesao_responsavel_ids`), com o prazo da resposta
  ESCRITO: 2 dias úteis (1 na saída por engano, Q50) contados no dia da unidade — o mesmo que o
  associado lê;
* unidade sem responsável: a regra única de quem recebe (`res.company._gz_adesao_responsaveis()`
  = `_gz_contato_responsaveis`, obra 2811 F2.2): o ADMINISTRADOR (conselho V3, PRD-1, dono
  09/11 19:04). Antes recusava (PRD-8, texto C9) e o
  falecimento não suspendia as mensagens naquela unidade. A área lê `_gz_vai_ao_administrador`;
* a tarefa é do tipo "Gestão de contratos" (`TIPO_GESTOR`, obra 2811 F2.1): cai na caixa "Para o
  gestor"; vencida e aberta, entra no resumo diário (`_gz_resumo_secao_vencidos`, F2.5);
* falecimento (motivo 2): chama o núcleo (`res.partner._gz_registrar_falecimento`, PLANO §3.3), que
  suspende as mensagens DA PESSOA na hora e dá ao gestor 5 dias úteis para confirmar (O4);
* falecimento e separação NÃO mandam mensagem (O3): o protocolo sai na tela para a recepção entregar
  à pessoa. Nos outros motivos a área manda o protocolo pelo momento `protocolo_gestor` (N2b);
* separação sem o titular (O9, dono 08/11 22:23: "só o titular pode assinar"): o dependente adulto
  não assina a própria saída — a recepção registra para o gestor com o motivo "separacao".
  Obra 0512 (Q49): a saída do dependente adulto voltou ao balcão (ele mesmo assina); a separação
  aqui é o caso em que o gestor decide a família (quem fica com o contrato);
* obra 0512 (Q50): "Saída por engano" (`saida_engano`) — a recepção tirou alguém sem querer e o
  gestor desfaz a saída. O prazo da resposta é de 1 dia útil SÓ neste motivo
  (`DIAS_UTEIS_POR_MOTIVO`); os outros seguem 2. O prazo é calculado uma vez
  (`_gz_responder_ate`) e gravado em `responder_ate`: a tarefa, a mensagem ao associado, o cartão
  e o resumo diário leem dali;
* obra 0512 (avaliação de 05/12, item a): no falecimento do titular e na separação, o gestor
  "Conclui a transferência" a partir do registro — o assistente do NÚCLEO
  (`gz.clinica.contrato.transferir.wizard`) abre com o vínculo do titular e o motivo preenchidos;
  a regra (quem transfere, adulto, provas) continua lá.

Prova imutável: nasce só pelo servidor (marca `gz_registro_gestor`), os dados não mudam depois e nada
se apaga. "Respondido" é a tarefa feita: o Odoo 19 ARQUIVA a atividade feita, com `date_done`
(`mail.activity._action_done` → `action_archive`) — a situação é lida das atividades.
"""
from datetime import datetime, time, timedelta

import pytz

from odoo import api, fields, models
from odoo.exceptions import UserError
from odoo.tools import plaintext2html

from odoo.addons.gz_base import dias_uteis
from odoo.addons.gz_clinica.models.gestor_caixa import TIPO_GESTOR
from odoo.addons.gz_clinica.models.gz_marcas import MARCA, gz_marca

import logging

from .adesao import celular_do_cadastro
from .higiene import primeiro_nome_seguro, sem_invisiveis
from .mensagens import ASSUNTOS_PROTOCOLO, ESTADOS_ENVIO_ABERTOS

#: os motivos (C3; obra 0512 Q50: + "Saída por engano"): código, título, a linha de ajuda e o
#: exemplo do campo da frase (C4)
MOTIVOS_GESTOR = (
    ("cobranca", "Cobrança",
     "Valor na conta de luz, cobrança em dobro, débito que não reconhece.",
     # obra 2811 (D2): sem preço no exemplo (o "normal é R$ 49" não é o de nenhuma unidade; o
     # preço vem só do convênio)
     "Ex.: veio cobrado em dobro na conta de outubro."),
    ("falecimento", "Falecimento",
     "Registre a data. As mensagens para essa pessoa param na hora.", ""),
    ("conta_luz", "Conta de luz no nome de outra pessoa",
     "Cônjuge, pais, dono do imóvel. O gestor decide se aceita.",
     "Ex.: a conta está no nome do marido, José."),
    ("multa", "Isenção de multa", "A pessoa quer sair sem pagar a multa.",
     "Ex.: vai morar com a filha em outra cidade."),
    # O9 (dono, 08/11 22:23): só o titular assina a saída — o dependente adulto que quer sair sem
    # ele vira registro para o gestor, com este motivo
    # obra 0512 (Q49): só SAIR o dependente adulto assina no balcão; aqui fica a separação que o
    # gestor decide (quem fica com o contrato — "Concluir transferência" no registro)
    ("separacao", "Separação sem o titular",
     "Quem fica com o contrato depois da separação: o gestor decide. Só para sair, o dependente "
     "adulto assina a própria saída na recepção.",
     "Ex.: separou em setembro e quer ficar com o contrato."),
    # obra 0512 (Q50): a recepção tirou alguém sem querer; o gestor desfaz a saída (1 dia útil)
    ("saida_engano", "Saída por engano",
     "A recepção tirou alguém do contrato sem querer. O gestor desfaz a saída em até 1 dia útil.",
     "Ex.: tiramos a Ana no lugar do Pedro, hoje de manhã."),
    ("outro", "Outro",
     "Troca de plano, apagar dados, \"Não fui eu\" com termo assinado, 2ª troca de contato…",
     "O que a pessoa pediu, em uma frase."),
)
#: O3: nestes motivos nenhuma mensagem sai (o contato do cadastro é o de quem faleceu, ou o do
#: titular de quem quer sair) — o protocolo aparece na tela
SEM_MENSAGEM = ("falecimento", "separacao")
FRASE_MAX = 200
DIAS_UTEIS_RESPOSTA = 2
#: obra 0512 (Q50): o prazo da resposta que foge dos 2 dias úteis (só a saída por engano)
DIAS_UTEIS_POR_MOTIVO = {"saida_engano": 1}
#: obra 0512 (avaliação 05/12, a): o motivo do registro → o motivo da transferência do núcleo
#: (`MOTIVOS_TRANSFERENCIA`, gz_clinica/models/vinculo_transferencia.py)
MOTIVO_TRANSFERENCIA = {"falecimento": "obito", "separacao": "separacao"}
DIAS_DA_SEMANA = ("segunda-feira", "terça-feira", "quarta-feira", "quinta-feira", "sexta-feira",
                  "sábado", "domingo")
MARCA_REGISTRO = "gz_registro_gestor"
_logger = logging.getLogger(__name__)
#: os campos que são a prova (não mudam depois de gravados)
CAMPOS_DO_REGISTRO = ("name", "company_id", "motivo", "frase", "titular_id", "vinculo_id",
                      "pedido_id", "pessoa_id", "falecimento_data", "autor_id", "autor_nome",
                      "responder_ate", "mensagem", "mensagem_enfileirada")


def dias_uteis_do_motivo(motivo):
    """Quantos dias úteis o gestor tem para responder neste motivo (Q50: 1 na saída por engano;
    2 nos outros)."""
    return DIAS_UTEIS_POR_MOTIVO.get(motivo, DIAS_UTEIS_RESPOSTA)


def dias_uteis_depois(dia, quantos=DIAS_UTEIS_RESPOSTA):
    """O dia útil que fica `quantos` dias úteis depois de `dia` — Q9 (11/11/2026): pela função
    única do gz_base (calendário civil, com os feriados nacionais); a cópia "segunda a sexta"
    prometia ao associado uma resposta num feriado."""
    return dias_uteis.somar_dias_uteis(dia, quantos)


def data_escrita(dia):
    """"quarta-feira, 11/11" (a data da resposta como o associado lê)."""
    return "%s, %s" % (DIAS_DA_SEMANA[dia.weekday()], dia.strftime("%d/%m")) if dia else ""


class GzClinicaRegistroGestor(models.Model):
    _name = "gz.clinica.registro.gestor"
    _description = "Registro para o gestor (protocolo)"
    _inherit = ["mail.thread", "mail.activity.mixin"]
    _order = "id desc"

    name = fields.Char("Protocolo", required=True, readonly=True, copy=False, index=True,
                       default="/")
    company_id = fields.Many2one("res.company", "Unidade", required=True, readonly=True, index=True,
                                 ondelete="restrict")
    motivo = fields.Selection([(m[0], m[1]) for m in MOTIVOS_GESTOR], "Motivo", required=True,
                              readonly=True)
    frase = fields.Char("O que a pessoa pediu", readonly=True,
                        help="Uma frase, escrita pela recepção (até 200 letras).")
    titular_id = fields.Many2one("res.partner", "Titular", readonly=True, index=True,
                                 ondelete="set null")
    vinculo_id = fields.Many2one("gz.clinica.paciente.convenio", "Contrato (vínculo do titular)",
                                 readonly=True, index=True, ondelete="set null")
    pedido_id = fields.Many2one("gz.clinica.adesao", "Pedido", readonly=True, index=True,
                                ondelete="set null")
    pessoa_id = fields.Many2one("res.partner", "Sobre quem", readonly=True, ondelete="set null",
                                help="No falecimento, quem faleceu; na separação, o dependente que "
                                     "quer sair.")
    falecimento_data = fields.Date("Data do falecimento", readonly=True)
    autor_id = fields.Many2one("res.users", "Registrado por", readonly=True, ondelete="set null")
    autor_nome = fields.Char("Registrado por (nome na hora)", readonly=True)
    responder_ate = fields.Date("Resposta até", readonly=True,
                                help="2 dias úteis depois do registro (1 na saída por engano), "
                                     "no dia da unidade: o prazo que o associado recebe escrito.")
    mensagem = fields.Char("Protocolo ao associado", readonly=True,
                           help="Para onde a mensagem com o protocolo foi registrada (\"WhatsApp de "
                                "{primeiro nome}\" — nunca o número: depois de uma troca de "
                                "contato ele seria o contato anterior, CD-2), ou por que nenhuma "
                                "saiu (falecimento, separação, sem contato comprovado).")
    mensagem_enfileirada = fields.Boolean(
        "Protocolo na fila para o associado", readonly=True,
        help="A mensagem entrou na fila do WhatsApp. A fila ainda pode descartá-la (janela, "
             "número marcado como errado no intervalo): o envio de fato está na fila.")
    gz_pode_concluir_transferencia = fields.Boolean(
        "Pode concluir a transferência", compute="_compute_gz_pode_concluir_transferencia",
        help="Falecimento do titular ou separação, com a família ativa e alguém para assumir, e "
             "você pode transferir (gestor ou administrador).")

    # ── prova imutável ──────────────────────────────────────────────────
    @api.model_create_multi
    def create(self, vals_list):
        if not gz_marca(self.env, MARCA_REGISTRO):
            raise UserError(self.env._(
                "O registro para o gestor nasce só pela Gestão de Contratos (com o protocolo)."))
        for vals in vals_list:
            if vals.get("name", "/") == "/":
                vals["name"] = self.env["ir.sequence"].sudo().next_by_code(
                    "gz.clinica.registro.gestor") or "/"
        return super().create(vals_list)

    def write(self, vals):
        if set(CAMPOS_DO_REGISTRO) & set(vals) and not gz_marca(self.env, MARCA_REGISTRO):
            raise UserError(self.env._("O registro para o gestor não se altera: é a prova do que "
                                       "foi pedido. Responda pela tarefa."))
        return super().write(vals)

    @api.ondelete(at_uninstall=False)
    def _gz_nao_se_apaga(self):
        raise UserError(self.env._("O registro para o gestor não se apaga (é a prova do protocolo)."))

    # ── a regra ────────────────────────────────────────────────────────
    @api.model
    def _gz_motivos(self, empresa=None):
        """[{"codigo", "titulo", "ajuda", "exemplo", "mensagem", "dias_uteis"}] — a janela (C3/C4).
        Com `empresa`, também "data_resposta" (o prazo daquele motivo, escrito: Q50)."""
        motivos = []
        for codigo, titulo, ajuda, exemplo in MOTIVOS_GESTOR:
            motivo = {"codigo": codigo, "titulo": titulo, "ajuda": ajuda, "exemplo": exemplo,
                      "mensagem": codigo not in SEM_MENSAGEM,
                      "dias_uteis": dias_uteis_do_motivo(codigo)}
            if empresa:
                motivo["data_resposta"] = data_escrita(self._gz_responder_ate(empresa, codigo))
            motivos.append(motivo)
        return motivos

    @api.model
    def _gz_destinatarios(self, empresa):
        """Quem recebe a tarefa: a regra única (`_gz_adesao_responsaveis`): os responsáveis da
        unidade; sem eles, os gestores da unidade; sem nenhum, o administrador (obra 2811, F2.2)."""
        return empresa.sudo()._gz_adesao_responsaveis()

    @api.model
    def _gz_vai_ao_administrador(self, empresa):
        """A unidade não tem responsável: o registro vai ao administrador (PRD-1). Para a área
        dizer isso na janela, no lugar do "sem gestor" que desligava o registro. Obra 2811 (F2.2):
        o filtro da MESMA regra de quem recebe — o responsável inativo ou de portal não conta; e,
        sem responsável, os gestores da unidade recebem antes do administrador: só é "ao
        administrador" quando a regra única cai nele."""
        admin = self.env.ref("base.user_admin")
        return empresa.sudo()._gz_adesao_responsaveis() == admin \
            and admin not in empresa.sudo()._gz_adesao_responsaveis_validos()

    @api.model
    def _gz_responder_ate(self, empresa, motivo=None):
        """O dia da resposta, contado do dia da unidade: 2 dias úteis; 1 na saída por engano
        (Q50). Sem `motivo`: o prazo padrão (2)."""
        return dias_uteis_depois(empresa._gz_hoje(), dias_uteis_do_motivo(motivo))

    @api.model
    def _gz_frase_limpa(self, frase):
        return " ".join(sem_invisiveis(frase if isinstance(frase, str) else "").split())

    @api.model
    def _gz_registrar(self, empresa, motivo, frase="", autor=None, vinculo=None, pedido=None,
                      pessoa=None, falecimento_data=None, certidao=None):
        """Grava o registro, a tarefa aos responsáveis e (falecimento) a suspensão das mensagens da
        pessoa e a mensagem do protocolo (`_gz_avisar_protocolo`). Devolve o registro. `UserError`
        com o texto da tela quando não pode (nada fica: quem chama roda num savepoint).
        `certidao`: a foto da certidão em base64 (ou um `ir.attachment`), como o núcleo pede."""
        autor = autor or self.env.user
        empresa = empresa.sudo()
        if motivo not in dict((m[0], m[1]) for m in MOTIVOS_GESTOR):
            raise UserError(self.env._("Escolha o motivo."))
        responsaveis = self._gz_destinatarios(empresa)
        texto = self._gz_frase_limpa(frase)
        if len(texto) > FRASE_MAX:
            raise UserError(self.env._("Resuma em até %s letras.", FRASE_MAX))
        if motivo == "outro" and not texto:
            raise UserError(self.env._("Escreva em uma frase o que a pessoa pediu."))
        if motivo == "saida_engano" and not texto:
            # quem saiu não está mais na família (`_gz_pessoas_da_familia`): a frase diz quem foi
            raise UserError(self.env._("Escreva quem saiu por engano (e quem devia ter saído, se "
                                       "for o caso)."))
        vinculo = vinculo.sudo() if vinculo else self.env["gz.clinica.paciente.convenio"].sudo()
        pedido = pedido.sudo() if pedido else self.env["gz.clinica.adesao"].sudo()
        titular = self._gz_conferir_familia(empresa, vinculo, pedido)
        pessoa = pessoa.sudo() if pessoa else self.env["res.partner"].sudo()
        if pessoa and pessoa not in self._gz_pessoas_da_familia(vinculo, pedido):
            raise UserError(self.env._("Esta pessoa não é desta família."))
        if motivo == "separacao" and (not pessoa or pessoa == titular):
            raise UserError(self.env._("Escolha quem quer sair (o dependente adulto)."))
        if motivo == "falecimento":
            if not pessoa:
                raise UserError(self.env._("Escolha quem faleceu."))
            if not falecimento_data:
                raise UserError(self.env._("Informe a data do falecimento."))
            if falecimento_data > empresa._gz_hoje():
                raise UserError(self.env._("A data do falecimento não pode ser depois de hoje."))
        responder = self._gz_responder_ate(empresa, motivo)
        criado = self.sudo().with_context(**{MARCA_REGISTRO: MARCA, "mail_create_nolog": True,
                                              "tracking_disable": True}).create({
            "company_id": empresa.id, "motivo": motivo, "frase": texto or False,
            "titular_id": titular.id if titular else False,
            "vinculo_id": vinculo.id or False, "pedido_id": pedido.id or False,
            "pessoa_id": pessoa.id if pessoa else False,
            "falecimento_data": falecimento_data or False,
            "autor_id": autor.id, "autor_nome": (autor.sudo().name or "")[:120],
            "responder_ate": responder,
        })
        # a marca fica só na criação: o registro que segue (e o que volta a quem chamou) não a leva
        registro = self.sudo().browse(criado.id)
        if motivo == "falecimento":
            nota = self.env._("Registrado para o gestor no protocolo %s.", registro.name)
            pessoa.sudo()._gz_registrar_falecimento(falecimento_data, autor, empresa,
                                                    certidao=certidao, nota=nota)
        registro._gz_tarefa(responsaveis)
        registro._gz_avisar_protocolo()
        return self.browse(registro.id)

    @api.model
    def _gz_conferir_familia(self, empresa, vinculo, pedido):
        """O titular do registro, com a unidade e a família conferidas AQUI (o módulo entrega a sua
        regra sozinho; quem chama não é confiável): o vínculo é o de um TITULAR de convênio desta
        unidade (ou do convênio sem unidade, que vale em todas), o pedido é desta unidade, e os dois,
        quando vêm juntos, são da mesma pessoa. `UserError` senão."""
        if not vinculo and not pedido:
            raise UserError(self.env._("Abra o registro pela família ou pelo pedido."))
        if vinculo:
            if vinculo.tipo_titularidade != "titular" \
                    or vinculo.convenio_id.convenio_company_id.id not in (empresa.id, False):
                raise UserError(self.env._("Este contrato não é desta unidade."))
        if pedido and pedido.company_id != empresa:
            raise UserError(self.env._("Este pedido não é desta unidade."))
        if vinculo and pedido and pedido.titular_id != vinculo.paciente_id:
            raise UserError(self.env._("O pedido não é desta família."))
        return vinculo.paciente_id if vinculo else pedido.titular_id

    @api.model
    def _gz_pessoas_da_familia(self, vinculo, pedido):
        """Quem pode ser a pessoa do registro: o titular e os dependentes da família (também os
        que esperam a aprovação), ou, só com o pedido, o titular e as pessoas do pedido."""
        if vinculo:
            dependentes = self.env["gz.clinica.paciente.convenio"]._gz_vinculos_familia(
                vinculo.paciente_id, vinculo.convenio_id, incluir_pendentes=True)
            return (vinculo.paciente_id | dependentes.paciente_id).sudo()
        return (pedido.titular_id | pedido.dependente_ids.partner_id).sudo()

    def _gz_rotulo(self):
        self.ensure_one()
        return dict((m[0], m[1]) for m in MOTIVOS_GESTOR).get(self.motivo, "")

    def _gz_tarefa(self, responsaveis):
        """A tarefa de cada responsável, com o prazo escrito, e a nota no histórico (a frase
        escapada: texto da recepção nunca vira HTML)."""
        self.ensure_one()
        registro = self.sudo()
        quem = registro.pessoa_id or registro.titular_id
        resumo = self.env._("Protocolo %(p)s · %(m)s · %(n)s", p=registro.name,
                            m=registro._gz_rotulo(), n=quem.name or "")
        corpo = plaintext2html(self.env._(
            "%(m)s, registrado na Gestão de Contratos por %(u)s. Responder à pessoa até %(d)s.",
            m=registro._gz_rotulo(), u=registro.autor_nome or "",
            d=data_escrita(registro.responder_ate)))
        if registro.frase:
            corpo += plaintext2html(self.env._("O que a pessoa pediu: %s", registro.frase))
        if self._gz_vai_ao_administrador(registro.company_id):
            corpo += plaintext2html(self.env._(
                "Esta unidade não tem responsável cadastrado: o registro veio ao administrador. "
                "Cadastre os \"Responsáveis\" da unidade nas Configurações (Autoatendimento do "
                "convênio)."))
        if registro.motivo == "falecimento":
            corpo += plaintext2html(self.env._(
                "Falecimento de %(n)s em %(d)s. As mensagens para essa pessoa foram suspensas; "
                "confirme com a certidão (botão \"Confirmar falecimento\" no cadastro) ou as "
                "mensagens voltam sozinhas. Quem passa a ser o titular, e se a família continua, "
                "você decide e fala com a família.", n=quem.name or "",
                d=registro.falecimento_data.strftime("%d/%m/%Y")
                if registro.falecimento_data else ""))
        for usuario in responsaveis:
            registro.activity_schedule(TIPO_GESTOR,
                                       date_deadline=registro.responder_ate, summary=resumo,
                                       note=corpo, user_id=usuario.id)
        registro.message_post(body=corpo, subtype_xmlid="mail.mt_note",
                              author_id=registro.autor_id.partner_id.id or False)
        if registro.titular_id:
            registro.titular_id.with_context(gz_registro_clinico=True).message_post(
                body=plaintext2html(self.env._("Registrado para o gestor: %(p)s · %(m)s, por %(u)s.",
                                               p=registro.name, m=registro._gz_rotulo(),
                                               u=registro.autor_nome or "")),
                subtype_xmlid="mail.mt_note",
                author_id=registro.autor_id.partner_id.id or False)
        return True

    # ── concluir a transferência (obra 0512, avaliação de 05/12, item a) ──
    def _gz_vinculo_para_transferir(self):
        """O vínculo do titular que o assistente de transferência do núcleo recebe, ou vazio
        quando não há transferência a concluir por este registro: o motivo não é falecimento nem
        separação; a família não está ativa (sem vínculo de titular ativo — já transferida ou
        cancelada); no falecimento, quem faleceu não é o titular; ou não há dependente ativo para
        assumir. A permissão (quem transfere) não entra aqui: `_gz_pode_transferir` do núcleo."""
        self.ensure_one()
        registro = self.sudo()
        Vinculo = self.env["gz.clinica.paciente.convenio"].sudo()
        if registro.motivo not in MOTIVO_TRANSFERENCIA:
            return Vinculo
        vinculo = registro.vinculo_id or registro.pedido_id.titular_vinculo_id
        if not vinculo or not vinculo.ativo or vinculo.tipo_titularidade != "titular":
            return Vinculo
        if registro.motivo == "falecimento" and registro.pessoa_id \
                and registro.pessoa_id != vinculo.paciente_id:
            return Vinculo  # faleceu um dependente: não há titularidade a passar
        if not Vinculo._gz_vinculos_familia(vinculo.paciente_id, vinculo.convenio_id):
            return Vinculo
        return vinculo

    @api.depends_context("uid")
    @api.depends("motivo", "pessoa_id", "vinculo_id.ativo", "vinculo_id.tipo_titularidade",
                 "pedido_id")
    def _compute_gz_pode_concluir_transferencia(self):
        pode = self.env["gz.clinica.paciente.convenio"]._gz_pode_transferir()
        for registro in self:
            registro.gz_pode_concluir_transferencia = pode and isinstance(registro.id, int) \
                and bool(registro._gz_vinculo_para_transferir())

    def action_gz_concluir_transferencia(self):
        """"Concluir transferência": abre o assistente do núcleo com o vínculo do titular e o motivo
        (falecimento → óbito; separação → separação). Na separação, quem quer ficar com o
        contrato (a pessoa do registro) já vem como o novo titular, se for dependente ativo. A
        regra (gestor, adulto, provas, termo do novo titular) é do núcleo, na conclusão."""
        self.ensure_one()
        self.env["gz.clinica.paciente.convenio"]._gz_exigir_gestor_transferencia()
        self.check_access("read")
        vinculo = self._gz_vinculo_para_transferir()
        if not vinculo:
            raise UserError(self.env._(
                "Não há transferência a concluir por este registro: a família não está ativa, "
                "não há dependente ativo para assumir ou o assunto não é falecimento do titular "
                "nem separação."))
        registro = self.sudo()
        contexto = {"default_vinculo_id": vinculo.id,
                    "default_motivo_tipo": MOTIVO_TRANSFERENCIA[registro.motivo],
                    "default_motivo": self.env._("Registro para o gestor %s.", registro.name)}
        if registro.motivo == "falecimento":
            contexto["default_antigo_fica"] = "sai"
        elif registro.pessoa_id:
            novo = self.env["gz.clinica.paciente.convenio"].sudo()._gz_vinculos_familia(
                vinculo.paciente_id, vinculo.convenio_id).filtered(
                lambda v: v.paciente_id == registro.pessoa_id)[:1]
            if novo:
                contexto["default_novo_id"] = novo.id
        return {"type": "ir.actions.act_window", "name": self.env._("Transferir titularidade"),
                "res_model": "gz.clinica.contrato.transferir.wizard", "view_mode": "form",
                "target": "new", "context": contexto}

    def _gz_marcar_mensagem(self, texto, enfileirada=False):
        """Grava UMA vez para onde foi o protocolo (é prova: a segunda marcação não muda nada).
        Devolve True se gravou."""
        self.ensure_one()
        registro = self.sudo()
        if registro.mensagem:
            _logger.warning("Registro para o gestor %s: a mensagem do protocolo já foi registrada "
                            "(%s); a nova marcação (%s) foi ignorada.", registro.name,
                            registro.mensagem, texto)
            return False
        registro.with_context(**{MARCA_REGISTRO: MARCA}).write(
            {"mensagem": texto[:200], "mensagem_enfileirada": enfileirada})
        return True

    def _gz_avisar_protocolo(self):
        """A mensagem A3 com o protocolo (momento `protocolo_gestor` do N2b: ao celular ATUAL do
        cadastro do titular, sem pedido). Nunca no falecimento nem na separação (O3/SEG-9); nunca
        a contato que não é comprovado (PRD, padrão 5): sem celular, número marcado como errado ou
        pessoa que não recebe mais mensagens. Grava no registro para onde foi, ou por que não foi
        (o texto C7 da tela). Devolve o envio, ou vazio."""
        self.ensure_one()
        registro = self.sudo()
        Envio = self.env["gz.clinica.adesao.envio"].sudo()
        if registro.motivo in SEM_MENSAGEM or registro.motivo not in ASSUNTOS_PROTOCOLO:
            registro._gz_marcar_mensagem("Nenhuma mensagem (%s)" % (
                "falecimento" if registro.motivo == "falecimento" else "separação"))
            return Envio
        titular = registro.titular_id
        if not titular or not celular_do_cadastro(titular.phone or "") \
                or not titular._gz_recebe_mensagens() or titular._gz_adesao_numero_errado():
            registro._gz_marcar_mensagem("Nenhuma mensagem (sem contato comprovado)")
            return Envio
        envio = self.env["gz.clinica.adesao"]._gz_avisar(
            "protocolo_gestor", chave="protocolo_gestor:%s" % registro.name, pessoa=titular,
            empresa=registro.company_id, manual=True, imediato=True,
            contexto={"protocolo": registro.name, "assunto": registro.motivo,
                      "resposta_ate": fields.Date.to_string(registro.responder_ate)})
        if envio.estado not in ESTADOS_ENVIO_ABERTOS:
            # desligado na unidade (ou descartado já na fila): nada sai
            registro._gz_marcar_mensagem("Nenhuma mensagem (sem contato comprovado)")
            return Envio
        # CD-2: o número NÃO fica na prova (depois de uma troca, seria o contato anterior); a tela
        # da conclusão mostra o celular atual, na mesma requisição
        registro._gz_marcar_mensagem("WhatsApp de %s" % (
            primeiro_nome_seguro(titular.name or "") or titular.name or ""), enfileirada=True)
        return envio

    # ── a situação (o cartão "Com o gestor") ───────────────────────────
    def _gz_situacao(self, hoje):
        """{"texto", "tom"} (C8): "Aberto · resposta até dd/mm" | "Atrasado desde dd/mm" |
        "Respondido em dd/mm". As atividades feitas ficam arquivadas (com `date_done`)."""
        self.ensure_one()
        registro = self.sudo()
        atividades = self.env["mail.activity"].sudo().with_context(active_test=False).search(
            [("res_model", "=", self._name), ("res_id", "=", registro.id)])
        abertas = atividades.filtered("active")
        feitas = atividades.filtered(lambda a: not a.active and a.date_done).sorted("date_done")
        if feitas:
            # um responsável respondeu: está respondido (as tarefas dos outros se fecham junto,
            # `mail.activity._action_done` abaixo)
            return {"texto": "Respondido em %s" % feitas[0].date_done.strftime("%d/%m"),
                    "tom": "ok"}
        if not abertas:
            return {"texto": "Encerrado pelo gestor", "tom": "neutro"}
        if registro.responder_ate and hoje > registro.responder_ate:
            return {"texto": "Atrasado desde %s" % (
                registro.responder_ate + timedelta(days=1)).strftime("%d/%m"), "tom": "perigo"}
        return {"texto": "Aberto · resposta até %s" % (
            registro.responder_ate.strftime("%d/%m") if registro.responder_ate else "-"),
            "tom": "alerta"}

    # ── o resumo diário (obra 2811, F2.5; condição da R2 no parecer de operação) ──
    @api.model
    def _gz_dominio_vencidos(self, empresa, hoje):
        """Os registros da unidade com o prazo de resposta passado e a tarefa ainda aberta — o
        mesmo critério do "Atrasado desde" do cartão (`_gz_situacao`: `hoje > responder_ate`)."""
        abertas = self.env["mail.activity"].sudo().search(
            [("res_model", "=", self._name), ("active", "=", True)])
        return [("company_id", "=", empresa.id), ("responder_ate", "<", hoje),
                ("id", "in", list(set(abertas.mapped("res_id"))))]

    @api.model
    def _gz_resumo_secao_vencidos(self, empresa, hoje, idade, limite=50):
        """A lista "Registro para o gestor sem resposta" do resumo diário que já existe
        (`gz.clinica.adesao._gz_resumo_diario_dados`): sem rotina nova, sem tela nova. Vazia:
        None. Nunca a frase da recepção (pode ter qualquer dado), só o protocolo e o motivo."""
        Registro = self.sudo()
        dominio = self._gz_dominio_vencidos(empresa, hoje)
        registros = Registro.search(dominio, order="responder_ate, id", limit=limite)
        if not registros:
            return None
        total = len(registros)
        if total >= limite:
            total = Registro.search_count(dominio)
        base = self.env["ir.config_parameter"].sudo().get_param("web.base.url", "").rstrip("/")
        fuso = empresa._gz_fuso()

        def atrasado_desde(registro):
            """O começo do atraso (a meia-noite depois do prazo, na unidade), em UTC sem fuso."""
            inicio = fuso.localize(datetime.combine(registro.responder_ate + timedelta(days=1),
                                                    time()))
            return inicio.astimezone(pytz.utc).replace(tzinfo=None)

        itens = []
        for registro in registros:
            quem = registro.pessoa_id or registro.titular_id
            convenio = registro.vinculo_id.convenio_id or registro.pedido_id.convenio_id
            itens.append({
                "pedido": registro.name or "",
                "tipo": self.env._("Registro para o gestor: %s", registro._gz_rotulo()),
                "titular": quem.name or "",
                "convenio": convenio.display_name if convenio else "",
                "detalhe": self.env._("resposta era até %(d)s; atrasado %(i)s",
                                      d=registro.responder_ate.strftime("%d/%m"),
                                      i=idade(atrasado_desde(registro))),
                "link": "%s/odoo/action-gz_clinica_adesao.action_gz_clinica_registro_gestor/%s"
                        % (base, registro.id),
            })
        return {
            "chave": "gestor", "titulo": self.env._("Registro para o gestor sem resposta no prazo"),
            "curto": self.env._("Gestor sem resposta no prazo"),
            "ajuda": self.env._("O prazo de resposta à pessoa passou e a tarefa do gestor está "
                                "aberta. Responda e marque a tarefa como feita."),
            "cor": "#c0392b", "antigo": idade(atrasado_desde(registros[0])),
            "itens": itens, "total": total, "mais": total - len(registros),
        }

    def _gz_linha(self, hoje):
        """A linha do cartão "Com o gestor" (C8)."""
        self.ensure_one()
        registro = self.sudo()
        situacao = registro._gz_situacao(hoje)
        quando = pytz.utc.localize(registro.create_date).astimezone(
            registro.company_id._gz_fuso()) if registro.create_date else None
        return {"protocolo": registro.name, "assunto": registro._gz_rotulo(),
                "quando": quando.strftime("%d/%m") if quando else "",
                "por": primeiro_nome_seguro(registro.autor_nome or "") or registro.autor_nome or "",
                "situacao": situacao["texto"], "tom": situacao["tom"]}


class MailActivityRegistroGestor(models.Model):
    _inherit = "mail.activity"

    def _action_done(self, feedback=False, attachment_ids=None):
        """Revisão do R-FAM (Important 4): o registro vai a CADA responsável da unidade; quando um
        responde (marca a tarefa como feita), as tarefas dos outros sobre o mesmo registro se fecham
        — senão o outro recebe uma tarefa "atrasada" do que já foi respondido."""
        registros = {a.res_id for a in self if a.res_model == GzClinicaRegistroGestor._name}
        resultado = super()._action_done(feedback=feedback, attachment_ids=attachment_ids)
        if registros:
            irmas = self.env["mail.activity"].sudo().search(
                [("res_model", "=", GzClinicaRegistroGestor._name),
                 ("res_id", "in", list(registros))])
            if irmas:
                quem = self.env.user.name
                for registro in self.env[GzClinicaRegistroGestor._name].sudo().browse(
                        list(registros)).exists():
                    registro.message_post(body=self.env._(
                        "Respondido por %s: as tarefas dos outros responsáveis foram fechadas.",
                        quem), subtype_xmlid="mail.mt_note")
                irmas.unlink()
        return resultado
