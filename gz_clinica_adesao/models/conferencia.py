# -*- coding: utf-8 -*-
"""Conferência do pedido: a secretária da unidade (decisão do dono D1) e as ações da equipe.

A secretária ganha um usuário mínimo (`group_conferencia`, só `base.group_user` por baixo) que
enxerga o autoatendimento das unidades marcadas nele (Empresas permitidas) e aprova lá. Ela NÃO
escreve vínculo, linha de dependente, contato nem termo: quem grava é o sistema, em `sudo`, e só
DEPOIS de conferir que ela pode alterar o pedido (`check_access("write")` — a regra global por
empresa barra o pedido de uma unidade que não está nas empresas dela). O chatter registra o autor
real.

* `action_aprovar`: o OK final, humano. Ativa os dependentes aguardando; o aviso "aprovado" vai
  pela fila (`gz.clinica.adesao.envio`), nunca dentro da transação de quem clicou.
* `_gz_encerrar`: recusar ou encerrar com motivo (assistente) ou sem aviso (`action_cancelar`, o
  caminho do MCP). Cancela os termos não assinados e arquiva os dependentes que o pedido criou e
  que não têm outro vínculo nem consulta (decisão 6, A9 — reversível, o CPF fica).
* `termos_html`: os termos do pedido para quem não lê `gz.contrato` (N2), com o link da rota
  `/gz/adesao/<id>/termo/<contrato_id>` (`controllers/conferencia.py`).

Histórico: `action_aprovar` e `action_cancelar` vieram de `adesao.py` na fundação a0 (movimento
puro); a AD2G (onda a2, 15/10/2026) é a dona do comportamento acima.

Auditoria independente de 16/10/2026 (onda a4, AC1):
* achado 2 — o ACL de escrita da secretária abria o `write` genérico por RPC: agora quem é SÓ a
  conferência não grava campo nenhum do pedido fora do `sudo` do fluxo (`write`), e o formulário
  dela é só leitura (`get_view`);
* achado 4 — "uma empresa só" também quando a relação é gravada pelo grupo (`res.groups`) ou pela
  empresa (`res.company`);
* achado 13 — encerrar sem conseguir cancelar o termo vira tarefa do responsável da unidade
  (`_gz_tarefa_termo_nao_cancelado`) e nota no chatter, em vez de só o log.

Auditoria funcional de 17/10/2026 (onda c1, FC2):
* A2 — Aprovar recusa enquanto alguém do pedido está em "Conferir na recepção" e diz quem e o que
  fazer; a linha ganha "Tirar do pedido"; quem a recepção já ligou à família (pelo cadastro
  existente) entra como incluído; o cadastro arquivado pelo pedido ENCERRADO do mesmo titular é
  reativado e ligado de novo (`_gz_ligar_linhas`), em vez de cair na conferência; a mensagem
  "aprovado" diz quem ficou de fora (`_gz_frase_fora_do_pedido`); pedido sem ninguém para incluir
  não se aprova (encerra-se com o motivo);
* A4 — decisão do dono: a secretária pode ter VÁRIAS unidades (cobertura de férias) e vê e aprova
  só as marcadas nela — as regras por empresa continuam isolando. A trava "uma empresa só" virou
  coerência (`ResUsersConferencia`): quem é da conferência e é responsável de uma unidade precisa
  ter essa unidade nas Empresas permitidas, por qualquer lado da relação;
* B1 — aprovar e encerrar apagam o "aviso não entregue" (as tarefas abertas do pedido, "Ligar"
  inclusive, já se encerram com a situação final: `adesao.py`, `write`).
"""
import logging

from lxml import etree
from markupsafe import Markup

from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tools import html_escape

# A carga dos dados de um módulo (`install_mode` só do usuário do sistema, 1710c C1-3) e a marca do
# servidor: as duas moram no `gz_clinica` desde a FF3c (os termos automáticos usam a mesma regra).
from odoo.addons.gz_clinica.models.gz_marcas import MARCA, gz_na_carga_do_modulo

from .adesao import so_digitos

_logger = logging.getLogger(__name__)

#: os momentos de mensagem de um encerramento pela equipe (§2.9)
MOMENTOS_ENCERRAR = ("recusado", "cancelado")
#: RA-6 (correção 2 da obra 0512): o pedido já aprovado não se encerra; tirar alguém da família é
#: o "Tirar do contrato" da ficha, com o termo assinado pelo titular (ARQ-Q57) — nunca desligar o
#: vínculo à mão (o "Ativo" é só leitura e a gravação por fora fica registrada, Q63)
TEXTO_PEDIDO_JA_APROVADO = (
    "O pedido %s já foi aprovado: os dependentes estão na família. Para tirar alguém, use "
    "\"Tirar do contrato\" na ficha da pessoa (o titular assina o termo de exclusão).")
#: linhas que ainda pedem uma decisão da equipe antes de aprovar (A2): "Conferir na recepção" e a
#: que ainda não foi ligada à família ("Recebido")
LINHAS_A_RESOLVER = ("novo", "conferencia")
#: o pedido ainda em andamento: dá para tirar alguém dele
PEDIDO_EM_ANDAMENTO = ("aguardando_assinatura", "pendente")


def _juntar_nomes(nomes):
    """"Davi", "Davi e Ana", "Davi, Ana e Bia" (o mesmo jeito das mensagens)."""
    nomes = [n for n in nomes if n]
    if len(nomes) <= 1:
        return "".join(nomes)
    return "%s e %s" % (", ".join(nomes[:-1]), nomes[-1])
#: estados do pedido de assinatura que contam como "prazo vencido" na tela
ASSINATURA_VENCIDA = ("vencido",)
#: a equipe que grava o pedido pela tela (D1: recepção, gestor, administrador)
GRUPOS_EQUIPE = ("gz_clinica.group_recepcao", "gz_clinica.group_gestor", "base.group_system")
#: SÓ a conferência da unidade (a secretária): o grupo dela e nenhum da equipe (`has_groups`)
SO_CONFERENCIA = ",".join(("gz_clinica_adesao.group_conferencia",)
                          + tuple("!" + grupo for grupo in GRUPOS_EQUIPE))


class GzClinicaAdesaoConferencia(models.Model):
    _inherit = "gz.clinica.adesao"

    termos_html = fields.Html(
        "Termos", compute="_compute_termos_html", compute_sudo=True, sanitize=False,
        help="Os termos do pedido, com a situação e o link para baixar.")

    # ── A secretária não grava o pedido direto (achado 2, auditoria de 16/10/2026) ──
    @api.model
    def _gz_so_conferencia(self):
        """O usuário é SÓ a conferência da unidade (a secretária, D1): tem o grupo dela e nenhum
        da equipe (recepção, gestor, administrador)."""
        return self.env.user.has_groups(SO_CONFERENCIA)

    def write(self, vals):
        """A secretária não grava campo nenhum do pedido fora do fluxo.

        O ACL dela é de escrita (1,1,0,0) porque é ele que faz o `check_access("write")` dos botões
        e dos assistentes e o chatter (`_mail_post_access`) funcionarem — mas abria o `write`
        genérico por RPC (`call_kw`, `web_save`): `estado` concluía sem aprovar (dependente
        inativo, regras do plano puladas), `company_id` jogava o pedido na fila de outra unidade,
        `celular` desviava os links do processo para outro número. O fluxo dela (aprovar,
        assistentes, termo novo, "Já falei com a família") grava em `sudo` DEPOIS de conferir o
        acesso; fora de `su`, quem é só a conferência não grava nada."""
        if self and not self.env.su and self._gz_so_conferencia():
            raise AccessError(self.env._(
                "A conferência da unidade não altera o pedido direto: use os botões do pedido "
                "(Aprovar, Pedir documento, Recusar com motivo, Encerrar)."))
        return super().write(vals)

    @api.model
    def get_view(self, view_id=None, view_type="form", **options):
        """O formulário da secretária é só leitura (`edit="0"`): ela trabalha pelos botões e pelo
        chatter e não encontra campo que o `write` recusaria. A equipe segue com o formulário de
        sempre. Aqui, e não em `_get_view`: a arquitetura de `_get_view` fica em cache para todos
        os grupos (`_get_view_cache`)."""
        resultado = super().get_view(view_id, view_type, **options)
        if view_type == "form" and self._gz_so_conferencia():
            raiz = etree.fromstring(resultado["arch"])
            raiz.set("edit", "0")
            resultado = dict(resultado, arch=etree.tostring(raiz, encoding="unicode"))
        return resultado

    # ── Os termos, para quem não lê gz.contrato (N2) ─────────────────────
    def _gz_termos_todos(self):
        """Todos os termos do pedido (o principal e os complementares), inclusive os cancelados e
        recusados — o histórico que a conferência precisa ver. Em `sudo`: quem chama já conferiu
        o acesso ao pedido (o compute é de um registro lido; a rota confere antes)."""
        self.ensure_one()
        registro = self.sudo()
        return (registro.termo_ids | registro.contrato_id).sorted("id")

    def _gz_situacao_termo(self, termo, estados=None):
        """A situação de um termo na lista "Termos" da conferência (FR3, gancho da Gestão de
        Contratos: a área acrescenta "Substituído" por herança). Padrão: o estado do termo, ou
        "Prazo de assinatura vencido"."""
        estados = estados or dict(self.env["gz.contrato"]._fields["estado"].selection)
        if termo.estado != "assinado" and termo.request_id.state in ASSINATURA_VENCIDA:
            return self.env._("Prazo de assinatura vencido")
        if termo.estado == "assinado" and termo.sudo().assinatura_meio == "papel":
            return self.env._("Assinado em papel")      # FR9
        return estados.get(termo.estado, termo.estado or "")

    @api.depends("termo_ids", "contrato_id")
    def _compute_termos_html(self):
        estados = dict(self.env["gz.contrato"]._fields["estado"].selection)
        for rec in self:
            pedido = rec._origin
            termos = pedido._gz_termos_todos() if pedido.id else self.env["gz.contrato"]
            if not termos:
                rec.termos_html = False
                continue
            linhas = []
            for termo in termos:
                assinatura = termo.request_id
                situacao = pedido._gz_situacao_termo(termo, estados)
                quando = pedido._gz_hora_local(termo.data_assinatura, "%d/%m/%Y %H:%M") \
                    if termo.estado == "assinado" else ""
                url = "/gz/adesao/%d/termo/%d" % (pedido.id, termo.id)
                if termo.estado == "assinado" and termo.assinatura_meio == "papel":
                    rotulo = self.env._("Baixar o termo assinado em papel")    # FR9
                elif termo.estado == "assinado" and assinatura.documento_assinado:
                    rotulo = self.env._("Baixar o PDF assinado")
                elif termo.pdf or assinatura.documento:
                    rotulo = self.env._("Ver o documento (sem assinatura)")
                else:
                    rotulo = ""
                link = Markup('<a href="{u}" target="_blank" rel="noopener">{r}</a>').format(
                    u=url, r=rotulo) if rotulo else "—"
                linhas.append(Markup(
                    "<tr><td><strong>{n}</strong></td><td>{t}</td><td>{s}</td><td>{q}</td>"
                    "<td>{l}</td></tr>").format(
                        n=termo.name or "", t=termo.tipo_id.name or "", s=situacao,
                        q=quando or "—", l=link))
            rec.termos_html = Markup(
                '<table class="table table-sm o_gz_adesao_termos mb-0"><thead><tr>'
                "<th>{c1}</th><th>{c2}</th><th>{c3}</th><th>{c4}</th><th>{c5}</th>"
                "</tr></thead><tbody>{linhas}</tbody></table>").format(
                    c1=self.env._("Termo"), c2=self.env._("Tipo"), c3=self.env._("Situação"),
                    c4=self.env._("Assinado em"), c5=self.env._("Documento"),
                    linhas=Markup("").join(linhas))

    # ── Aprovar ──────────────────────────────────────────────────────────
    def _gz_rotulo_pedido(self):
        """ "Pré-cadastro" ou "Pedido de inclusão" (A14: o cadastro novo não é inclusão)."""
        self.ensure_one()
        return self.env._("Pré-cadastro") if self.tipo == "cadastro" \
            else self.env._("Pedido de inclusão")

    def _gz_exigir_termo_assinado(self):
        """Q59 (correção 1 da obra 0512; era só do balcão, 2611a ENG-06): quem entra na família
        entra com um termo ASSINADO — em TODO canal que aprova (o "Aprovar" do backend e o do
        balcão chamam `action_aprovar`). Sem termo assinado nenhum: recusa, com o que fazer. E
        cada dependente que entra está num termo assinado (quem foi ligado depois da assinatura
        assina o dele)."""
        self.ensure_one()
        assinados = self._gz_termos().filtered(lambda c: c.estado == "assinado")
        if not assinados:
            raise UserError(self.env._(
                "Este pedido não tem termo assinado. Use \"Reenviar o link\" (o termo novo vai "
                "ao titular) ou, sem celular, o termo em papel; aprove depois da assinatura."))
        cobertos = assinados.mapped("dependente_vinculo_ids")
        descobertos = self.sudo().dependente_ids.filtered(
            lambda l: l.situacao == "aguardando" and l.vinculo_id
            and l.vinculo_id not in cobertos)
        if descobertos:
            raise UserError(self.env._(
                "%(n)s ainda não está em um termo assinado (entrou depois da assinatura). Use "
                "\"Reenviar o link\" para o titular assinar o termo dele e aprove depois.",
                n=", ".join(descobertos.mapped("nome"))))

    def action_aprovar(self):
        """O OK FINAL, humano: ativa os dependentes aguardando. As regras do plano (limite,
        quarentena, trocas) são conferidas aqui, ao ativar — se recusarem, a mensagem aparece
        para quem clicou.

        Quem clica precisa poder ALTERAR o pedido (a regra por empresa barra o de outra unidade);
        conferido isso, o fluxo roda em `sudo` — a secretária não escreve vínculo, linha nem
        contato — e o chatter registra quem aprovou. O associado é avisado pela fila.

        Ninguém fica de fora calado (A2, auditoria funcional de 17/10/2026): antes, a linha em
        "Conferir na recepção" era ignorada — o pedido concluía sem ela (ou vazio, sem mensagem) e
        a família achava que tinha incluído. Agora: quem a recepção já ligou à família entra como
        incluído; quem ainda está para conferir barra a aprovação, com o nome e o que fazer; quem a
        equipe tirou do pedido aparece na nota (e na mensagem "aprovado"); sem ninguém para
        incluir, o pedido não se aprova — encerra-se com o motivo."""
        self.check_access("write")
        usuario = self.env.user
        for rec in self.sudo():
            if rec.estado != "pendente":
                raise UserError(self.env._("Só pedidos pendentes de conferência são aprovados."))
            if rec.termo_alerta:
                raise UserError(self.env._(
                    "O titular recusou o termo ou o prazo de assinar venceu: gere um termo novo e "
                    "espere a assinatura, ou encerre o pedido."))
            # 1710c (C1-1): a inclusão com troca de celular não tem termo até a troca ser
            # confirmada — sem esta trava, "nenhum termo a assinar" passaria por "tudo assinado".
            rec._gz_conferir_troca()
            if rec._gz_termos().filtered(lambda c: c.estado != "assinado"):
                raise UserError(self.env._(
                    "O termo ainda não foi assinado. Aguarde a assinatura, ou encerre o pedido."))
            rec._gz_exigir_termo_assinado()
            # BUG-06/C12: na INCLUSÃO o dono do contrato é o titular — com falecimento informado
            # ou confirmado (também o registrado depois do envio), a família não ganha dependente
            # (quem liga é o dependente: a trava do vínculo não o pega). Pré-cadastro: o titular e os
            # dependentes que NÃO podem ligar são recusados pelo próprio vínculo, com a frase.
            if rec.tipo != "cadastro":
                self.env["gz.clinica.paciente.convenio"]._gz_recusar_inclusao_se_titular_falecido(
                    rec.titular_vinculo_id.paciente_id or rec.titular_id)
            # 29/10/2026: quem caiu em "Conferir na recepção" ANTES da regra pelo CPF do titular
            # (o pedido já estava parado) é reavaliado aqui — sem ninguém mexer em dado
            parados = rec.dependente_ids.filtered(lambda l: l.situacao == "conferencia")
            if parados:
                parados._gz_reativar_do_encerrado(rec)
            ja_na_familia = rec.dependente_ids._gz_resolver_ja_na_familia()
            resolver = rec.dependente_ids.filtered(lambda l: l.situacao in LINHAS_A_RESOLVER)
            if resolver:
                raise UserError(rec._gz_aviso_resolver(resolver))
            aguardando = rec.vinculo_ids.filtered("aguardando_aprovacao")
            if rec.tipo != "cadastro" and not aguardando and not ja_na_familia:
                raise UserError(self.env._(
                    "Ninguém deste pedido entra na família (quem estava nele foi tirado do pedido "
                    "ou removido pelo associado). Encerre o pedido com o motivo: o associado é "
                    "avisado pelo WhatsApp."))
            if rec.tipo == "cadastro":
                faltam = [dict(rec.FOTOS)[campo] for campo in rec._gz_fotos_faltando()]
                if faltam:
                    raise UserError(self.env._(
                        "Ainda faltam documentos de %(n)s: %(f)s. Use \"Pedir documento\" para "
                        "mandar o link pelo WhatsApp.", n=rec.t_nome or rec.name, f=", ".join(faltam)))
                rec._gz_ativar_titular()          # contato vira paciente; adesão corre aqui
            rec._gz_celular_na_aprovacao()        # o celular confirmado vira o do cadastro
            # Termo já assinado (ou dispensado): ativar não gera outro.
            aguardando.with_context(gz_termos_desligados=MARCA).write(
                {"ativo": True, "aguardando_aprovacao": False})
            rec.dependente_ids.filtered(lambda l: l.situacao == "aguardando").write(
                {"situacao": "incluido"})
            aviso_resolvido = rec.aviso_falhou
            # B1: o "aviso não entregue" era de uma mensagem do caminho; com o pedido concluído,
            # sai da lista e do resumo. As tarefas abertas ("Ligar" inclusive) se encerram com a
            # situação final (`write` do pedido).
            rec.write({"estado": "concluida", "concluida_em": fields.Datetime.now(),
                       "aviso_falhou": False})
            avisar = bool(aguardando) or bool(ja_na_familia) or rec.tipo == "cadastro"
            corpo = self.env._("%(t)s aprovado por %(u)s.", t=rec._gz_rotulo_pedido(), u=usuario.name)
            if ja_na_familia:
                corpo += " " + self.env._("Já estava na família (a recepção ligou o cadastro "
                                          "existente): %s.", ", ".join(ja_na_familia.mapped("nome")))
            fora = rec._gz_fora_do_pedido()
            if fora:
                corpo += " " + self.env._("Ficou de fora (tirado do pedido): %s.",
                                          ", ".join(fora.mapped("nome")))
            if aviso_resolvido:
                corpo += " " + self.env._("O aviso de mensagem não entregue foi encerrado.")
            if avisar:
                # 2611a (dono, 02/11): aprovar é sempre um clique de alguém da equipe — o "aprovado"
                # sai como envio MANUAL (no WhatsApp restrito, o automático ficava retido e a
                # tela dizia que o associado recebia)
                rec._gz_avisar("aprovado", manual=True)
                corpo += " " + self.env._("O associado é avisado pelo WhatsApp (mensagem na fila; "
                                          "a situação fica na aba Mensagens).")
            rec.message_post(body=corpo, author_id=usuario.partner_id.id,
                             message_type="comment", subtype_xmlid="mail.mt_note")
        return True

    def _gz_aviso_resolver(self, linhas):
        """A recusa do Aprovar com linha a resolver (A2): quem é, por quê, e os três caminhos —
        pensados para a secretária (usuário mínimo), que não liga cadastro mas tira do pedido."""
        self.ensure_one()
        quem = "; ".join("%s (%s)" % (linha.nome, (linha.motivo or self.env._(
            "a conferir na recepção")).strip().rstrip(".")) for linha in linhas)
        return self.env._(
            "Antes de aprovar, resolva quem está em \"Conferir na recepção\": %(q)s.\n"
            "• Para seguir sem a pessoa: \"Tirar do pedido\" na linha dela (aba Dependentes). Ao "
            "aprovar, a família é avisada de que ela ficou de fora.\n"
            "• Para incluí-la: a recepção liga o cadastro existente à família do titular (ficha do "
            "paciente, convênio do titular) e aprova de novo.\n"
            "• Ou encerre o pedido com o motivo.", q=quem)

    def _gz_termo_dos_resolvidos(self, usuario):
        """2611a: resolvidas as linhas de "Conferir na recepção" (a última tirada ou ligada), quem
        foi ligado depois da assinatura precisa do termo (complementar): ele nasce, vai ao titular
        (envio MANUAL: é a recepção agindo) e o pedido volta a esperar a assinatura. Sem ninguém
        novo a cobrir, nada muda. Devolve True se um termo foi para assinar."""
        self.ensure_one()
        registro = self.sudo()
        if registro.estado not in PEDIDO_EM_ANDAMENTO or registro.dependente_ids.filtered(
                lambda l: l.situacao == "conferencia"):
            return False
        # Só quando o pedido JÁ tem termo e alguém que entra não está em nenhum deles (quem a
        # recepção ligou). O pedido sem termo (envio automático do termo desligado) segue como era:
        # "Tirar do pedido" não faz nascer termo para quem já estava nele.
        termos = registro._gz_termos().filtered(lambda c: c.estado not in ("cancelado", "recusado"))
        cobertos = termos.mapped("dependente_vinculo_ids")
        if not termos or not registro.dependente_ids.filtered(
                lambda l: l.situacao == "aguardando" and l.vinculo_id
                and l.vinculo_id not in cobertos):
            return False
        erro = registro._gz_refazer_termos()
        novos = registro._gz_termos_a_assinar()
        if novos:
            nota = self.env._("Termo enviado ao titular para assinar quem a recepção incluiu: %s.",
                              ", ".join(novos.mapped("display_name")))
            registro.with_context(gz_autor_id=usuario.partner_id.id)._gz_voltar_a_assinatura(nota)
            registro._gz_avisar("assinar", chave="assinar:recepcao:%s" % novos.sorted("id")[-1].id,
                                manual=True)
            return True
        if erro:
            registro.motivo_pendencia = "\n".join(
                m for m in (registro.motivo_pendencia, erro) if m)
        return False

    def _gz_fora_do_pedido(self):
        """As linhas que a EQUIPE tirou do pedido ("Tirar do pedido") — não as que o associado
        removeu, que ele mesmo sabe."""
        self.ensure_one()
        return self.sudo().dependente_ids.filtered(
            lambda l: l.tirado_pela_equipe and l.situacao == "removido")

    def _gz_frase_fora_do_pedido(self):
        """A frase da mensagem "aprovado" sobre quem a equipe tirou do pedido (A2): "Davi ficou
        de fora deste pedido: a recepção explica e ajuda a resolver. " — vazia sem ninguém de
        fora. Só os primeiros nomes, como em {dependentes}; nunca o motivo (pode citar o cadastro
        de outra família). A mensagem a junta à {dependentes_frase} (`mensagens.py`)."""
        self.ensure_one()
        nomes = [(linha.nome or "").split()[0].capitalize() for linha in self._gz_fora_do_pedido()
                 if (linha.nome or "").split()]
        if not nomes:
            return ""
        if len(nomes) > 1:
            return self.env._("%s ficaram de fora deste pedido: a recepção explica e ajuda a "
                              "resolver. ", _juntar_nomes(nomes))
        return self.env._("%s ficou de fora deste pedido: a recepção explica e ajuda a resolver. ",
                          nomes[0])

    # ── A família que recomeça (A2) ───────────────────────────────────────
    def _gz_titulares_pelo_cpf(self):
        """O titular do pedido e os cadastros ARQUIVADOS com o MESMO CPF dele — o titular digitado
        errado num pedido encerrado (29/10/2026: nome do dependente com o CPF do titular). Só os
        arquivados: um ativo com o mesmo CPF é outro caso (duplicidade) e fica com a equipe."""
        self.ensure_one()
        titular = self.sudo().titular_id
        digitos = so_digitos(titular.vat)
        if len(digitos) != 11:
            return titular
        formatado = "%s.%s.%s-%s" % (digitos[:3], digitos[3:6], digitos[6:9], digitos[9:])
        arquivados = self.env["res.partner"].sudo().with_context(active_test=False).search([
            ("active", "=", False), ("vat", "in", [digitos, formatado]), ("id", "!=", titular.id)])
        return titular | arquivados

    def _gz_ligar_linhas(self, linhas):
        """Antes da regra comum (`adesao.py`): o dependente cujo cadastro foi ARQUIVADO quando um
        pedido do MESMO titular foi encerrado (decisão 6, `_gz_arquivar_do_cancelamento`) é
        reativado e ligado de novo, aguardando a aprovação — em vez de cair em "Conferir na
        recepção" pelo CPF (S22: a família encerrada por troca de celular refazia o pedido e os
        filhos travavam a aprovação). O resto segue a regra comum."""
        self.ensure_one()
        reativadas, vinculos, motivos = linhas._gz_reativar_do_encerrado(self)
        outros, mais_motivos = super()._gz_ligar_linhas(linhas - reativadas)
        ligados = self._gz_ligar_existentes_sem_contrato(linhas - reativadas, mais_motivos)
        return vinculos | outros | ligados, motivos + mais_motivos

    def _gz_ligar_existentes_sem_contrato(self, linhas, motivos):
        """2611b (decisão D1 do dono, 02/11: "ou é titular ou é dependente de titular — alguém
        paga"): a linha que foi para "Conferir na recepção" só porque o CPF já tem cadastro, de
        alguém SEM contrato ativo (ex-associado, paciente particular: ninguém paga por ele hoje),
        com o nome e o nascimento iguais aos do cadastro, liga sozinha — o cadastro existente,
        aguardando a aprovação. Titular ou dependente de outra família continua na recepção.
        Tira o motivo da linha ligada de `motivos` (a lista da regra comum). Devolve os vínculos."""
        Vinculo = self.env["gz.clinica.paciente.convenio"]
        ligados = Vinculo.browse()
        for linha in linhas.sudo().filtered(lambda l: l.situacao == "conferencia"):
            pessoa, situacao, _texto = linha._gz_cadastro_existente_situacao()
            if situacao != "pode" or not linha._gz_bate_com_o_cadastro(pessoa):
                continue
            antes = linha.motivo
            try:
                with self.env.cr.savepoint():
                    ligados |= linha._gz_ligar_cadastro_existente(pessoa, self.env._(
                        "Cadastro existente ligado sozinho: CPF, nome e nascimento iguais aos do "
                        "cadastro, que não tinha contrato ativo."), self.env._(
                        "%s: o CPF já tinha cadastro, sem contrato ativo, com o mesmo nome e "
                        "nascimento — ligado à família, aguardando a aprovação.", pessoa.name))
            except UserError:
                continue
            if antes in motivos:
                motivos.remove(antes)
        return ligados

    # ── Recusar / encerrar ───────────────────────────────────────────────
    def action_cancelar(self):
        """Encerrar o pedido. Sem contexto, ninguém é avisado (é o caminho do MCP, que registra o
        motivo no chatter antes); com `gz_motivo`/`gz_avisar`, o associado recebe o motivo pela
        fila. O formulário usa o assistente "Encerrar" (motivo obrigatório)."""
        self.check_access("write")
        contexto = self.env.context
        self._gz_encerrar(contexto.get("gz_motivo"), momento="cancelado",
                          avisar=bool(contexto.get("gz_avisar")))
        return True

    def _gz_encerrar(self, motivo, momento="cancelado", avisar=True, manual=False):
        """Recusa (`recusado`: não aprovado) ou encerra (`cancelado`: desistência, duplicado).

        Os dependentes aguardando deixam de aguardar (o vínculo inativo fica no histórico); no
        cadastro, o titular criado pelo pedido sai da base; os termos não assinados são
        cancelados; os dependentes que o pedido criou e que não têm outro vínculo nem consulta são
        arquivados (decisão 6, reversível); com `avisar`, o associado recebe o motivo pela fila.
        Quem chama confere o acesso ao pedido ANTES (`check_access("write")`). `manual` (2611a):
        a recusa/encerramento é um clique da equipe (o assistente) — a mensagem sai como envio
        manual; as rotinas (30 dias sem assinatura) continuam automáticas."""
        if momento not in MOMENTOS_ENCERRAR:
            raise ValueError("Momento de encerramento desconhecido: %r." % momento)
        motivo = (motivo or "").strip()
        if avisar and not motivo:
            raise UserError(self.env._("Escreva o motivo: é o que o associado vai ler."))
        usuario = self.env.user
        for rec in self.sudo():
            if rec.estado == "cancelada":
                continue
            if rec.estado == "concluida":
                # RA-6 (correção 2 da obra 0512): o caminho é o "Tirar do contrato" com termo
                # (ARQ-Q57), não desligar o vínculo
                raise UserError(self.env._(TEXTO_PEDIDO_JA_APROVADO, rec.name))
            rec.vinculo_ids.filtered("aguardando_aprovacao").write({"aguardando_aprovacao": False})
            if rec.tipo == "cadastro":
                rec.titular_vinculo_id.filtered("aguardando_aprovacao").write(
                    {"aguardando_aprovacao": False})
                if rec.titular_criado and rec.titular_id.gz_cadastro_pendente:
                    rec.titular_id.active = False      # nada fica na base
            nao_cancelados = []
            for contrato in rec._gz_termos().filtered(lambda c: c.estado != "assinado"):
                try:
                    with self.env.cr.savepoint():
                        contrato.envio_pendente = False
                        contrato.action_cancelar()
                except Exception as erro:  # noqa: BLE001 — isolado pelo savepoint; o pedido encerra assim mesmo
                    _logger.exception("GZ autoatendimento: termo de %s não cancelado", rec.name)
                    nao_cancelados.append((contrato, erro))
            arquivados = rec.dependente_ids._gz_arquivar_do_cancelamento()
            aviso_resolvido = rec.aviso_falhou
            # B1: o "aviso não entregue" sai com o pedido encerrado (as tarefas abertas, "Ligar"
            # inclusive, se encerram com a situação final no `write`); se a mensagem do
            # encerramento não chegar, a fila marca de novo.
            vals = {"estado": "cancelada", "aviso_falhou": False}
            if motivo:
                vals["motivo_pendencia"] = motivo
            rec.write(vals)
            if momento == "recusado":
                corpo = self.env._("Recusado por %(u)s: %(m)s", u=usuario.name, m=motivo or "—")
            else:
                corpo = self.env._("Encerrado por %(u)s: %(m)s", u=usuario.name, m=motivo or "—")
            if aviso_resolvido:
                corpo += " " + self.env._("O aviso de mensagem não entregue foi encerrado.")
            if nao_cancelados:
                # Depois do `write`: o "cancelada" encerra as atividades abertas do pedido.
                corpo += " " + rec._gz_tarefa_termo_nao_cancelado(nao_cancelados)
            if arquivados:
                corpo += " " + self.env._(
                    "Cadastros criados pelo pedido, sem outro vínculo nem consulta, arquivados (o "
                    "CPF fica; desarquive pelo contato se precisar): %s.",
                    ", ".join(arquivados.mapped("name")))
            if avisar:
                rec._gz_avisar(momento, contexto={"motivo": motivo}, manual=manual)
                corpo += " " + self.env._("O associado é avisado pelo WhatsApp com o motivo "
                                          "(mensagem na fila; a situação fica na aba Mensagens).")
            rec.message_post(body=corpo, author_id=usuario.partner_id.id,
                             message_type="comment", subtype_xmlid="mail.mt_note")
        return True

    def _gz_tarefa_termo_nao_cancelado(self, falhas):
        """Pedido encerrado com termo que o sistema NÃO conseguiu cancelar (achado 13 da auditoria
        de 16/10/2026). Antes só ia para o log: o pedido encerrava com o termo vivo — o associado
        ainda podia assinar — e ninguém recebia tarefa.

        `falhas`: [(termo, erro)]. Cada termo vira uma atividade NO PEDIDO (que toda a equipe da
        unidade abre — a recepção pode não ler `gz.contrato`), para o responsável da unidade do
        pedido (`gz.contrato._gz_responsavel_atividade`), com o nº do termo e o erro. Devolve a
        frase da nota do chatter. Quem chama já gravou o "cancelada" (que encerra as atividades
        abertas)."""
        self.ensure_one()
        registro = self.sudo()
        hoje = registro._gz_empresa()._gz_hoje()
        partes = []
        for contrato, erro in falhas:
            usuario = contrato._gz_responsavel_atividade()
            registro.activity_schedule(
                "mail.mail_activity_data_todo", date_deadline=hoje, user_id=usuario.id,
                summary=self.env._("Cancelar o termo %s à mão", contrato.name),
                note=html_escape(self.env._(
                    "O pedido %(p)s foi encerrado, mas o sistema não conseguiu cancelar o termo "
                    "%(t)s (%(e)s). Cancele-o em Contratos, para o associado não assinar o termo "
                    "de um pedido encerrado.", p=registro.name, t=contrato.name,
                    e=str(erro) or type(erro).__name__)))
            partes.append(self.env._("%(t)s (tarefa para %(u)s)", t=contrato.name, u=usuario.name))
        return self.env._("O sistema não conseguiu cancelar o termo %s: cancele à mão em Contratos.",
                          ", ".join(partes))


class GzClinicaAdesaoDependenteConferencia(models.Model):
    _inherit = "gz.clinica.adesao.dependente"

    # A2 (17/10/2026): a equipe também tira alguém do pedido — "Removido pelo associado" passou a
    # ser só um dos casos; o motivo da linha diz quem tirou e quando.
    situacao = fields.Selection(
        selection_add=[("removido", "Fora do pedido")],
        help="Recebido: chegou agora. Aguardando aprovação: ligado à família, inativo até a "
             "aprovação. Incluído: aprovado. Conferir na recepção: o sistema não ligou sozinho "
             "(CPF de quem já tem cadastro, limite do plano) — a aprovação espera uma decisão. "
             "Fora do pedido: o associado removeu ou a equipe tirou (o motivo diz quem).")
    tirado_pela_equipe = fields.Boolean(
        "Tirado pela equipe", readonly=True, copy=False,
        help="A equipe tirou esta pessoa do pedido (\"Tirar do pedido\"): o resto segue, e a "
             "mensagem de aprovação avisa a família de que ela ficou de fora.")

    def action_gz_tirar_do_pedido(self):
        """Botão "Tirar do pedido" da linha em "Conferir na recepção" (A2, auditoria funcional de
        17/10/2026): o pedido segue sem a pessoa, e a família fica sabendo pela mensagem
        "aprovado" (`_gz_frase_fora_do_pedido`). Vale para a secretária (que não liga cadastro) e
        para a equipe: confere que quem clica lê a linha e pode ALTERAR o pedido (a regra por
        empresa) ANTES do `sudo`. A linha nunca foi ligada à família — sem vínculo, fora do termo
        —, então não há o que desfazer."""
        self.check_access("read")
        self.adesao_id.check_access("write")
        usuario = self.env.user
        for linha in self.sudo():
            pedido = linha.adesao_id
            if pedido.estado not in PEDIDO_EM_ANDAMENTO:
                raise UserError(self.env._("Este pedido já foi encerrado."))
            if linha.situacao not in LINHAS_A_RESOLVER or linha.vinculo_id:
                raise UserError(self.env._(
                    "Por aqui sai do pedido só quem está em \"Conferir na recepção\". Quem já está "
                    "aguardando a aprovação sai pelo link do pedido (o associado altera) ou "
                    "encerrando o pedido."))
            antes = (linha.motivo or "").strip().rstrip(".")
            motivo = self.env._("Tirado do pedido por %(u)s em %(q)s.", u=usuario.name,
                                q=pedido._gz_agora_txt())
            if antes:
                motivo += " " + self.env._("Antes: %s.", antes)
            linha.write({"situacao": "removido", "tirado_pela_equipe": True, "motivo": motivo[:250]})
            pedido.message_post(
                body=self.env._("%(n)s tirado do pedido por %(u)s. Ao aprovar, a família é avisada "
                                "de que ficou de fora.", n=linha.nome, u=usuario.name),
                author_id=usuario.partner_id.id, message_type="comment",
                subtype_xmlid="mail.mt_note")
            # 2611a: era a última a resolver e alguém foi ligado pela recepção antes — o termo dele
            pedido._gz_termo_dos_resolvidos(usuario)
        return True

    # ── 2611a (dono, 02/11): "Usar o cadastro existente" — a recepção resolve na hora ──────
    def _gz_cadastro_existente_situacao(self):
        """(pessoa, situacao, texto) da linha em "Conferir na recepção" para a recepção decidir:
        `pode` — a pessoa (pelo CPF) não está em nenhuma família ativa: a recepção confere o
        documento e liga o cadastro existente a ESTA família; `familia` — já é dependente ativo
        DESTE titular (entra sozinha na aprovação); `outra` — dependente ativo de OUTRO titular
        (Editar contrato daquela família) e depois inclui aqui (decisão do dono, 02/11);
        `titular` — titular de contrato ativo (2611b): o aviso com os dependentes dele, o
        cancelamento do contrato dele e, depois, a inclusão aqui; `quarentena` (C13, O2D) — saiu
        desta família e está na quarentena do plano: a frase da aprovação, nada se liga; `sem` —
        não há cadastro com o CPF (a linha caiu por outro motivo, ex.: limite do plano): só "Tirar
        do pedido"."""
        self.ensure_one()
        linha = self.sudo()
        pessoa = linha._gz_paciente_do_cpf()
        if linha.situacao != "conferencia" or not pessoa:
            return pessoa, "sem", ""
        pedido = linha.adesao_id
        Vinculo = self.env["gz.clinica.paciente.convenio"].sudo()
        ativos = Vinculo.search([("paciente_id", "=", pessoa.id), ("ativo", "=", True)])
        if not ativos:
            # C13 (onda 2, O2D): quem saiu DESTA família e está na quarentena do plano não é
            # ligado (nem pela recepção, nem sozinho no envio): o termo de inclusão nasceria e a
            # aprovação o recusaria depois de assinado. A conta é a da aprovação (`gz_clinica`).
            quarentena = pedido.titular_vinculo_id.gz_quarentena_na_familia(pessoa) \
                if pedido.titular_vinculo_id else ""
            if quarentena:
                return pessoa, "quarentena", quarentena
            return pessoa, "pode", ""
        desta = ativos.filtered(lambda v: v.tipo_titularidade == "dependente"
                                and v.titular_id == pedido.titular_id
                                and v.convenio_id == pedido.titular_vinculo_id.convenio_id)
        if desta:
            return pessoa, "familia", self.env._(
                "%s já está nesta família: entra sozinho na aprovação.", pessoa.name)
        dependente = ativos.filtered(lambda v: v.tipo_titularidade == "dependente")[:1]
        if dependente:
            return pessoa, "outra", self.env._(
                "%(n)s é dependente de outro titular (%(t)s). Para trazer para esta família: "
                "exclua da família atual (Editar contrato de %(t)s) e, depois que a exclusão for "
                "assinada, inclua de novo aqui; ou tire do pedido e siga sem ele.",
                n=pessoa.name, t=dependente.titular_id.name or "outro titular")
        # 2611b (dono, 02/11): TITULAR de um contrato ativo — a recepção mostra o caminho, nesta
        # ordem: o aviso (com os dependentes dele), o cancelamento do contrato dele ("Exclusão ou
        # cancelamento": os dependentes saem junto, pela cascata do gz_clinica) e, livre, a
        # inclusão aqui. O sistema não cancela nada sozinho.
        titular = ativos.filtered(lambda v: v.tipo_titularidade != "dependente")[:1]
        deps = Vinculo.search([("titular_id", "=", pessoa.id), ("ativo", "=", True),
                               ("tipo_titularidade", "=", "dependente")])
        nomes = ", ".join(deps.mapped("paciente_id.name"))
        return pessoa, "titular", self.env._(
            "1) %(n)s já é titular do contrato da UC %(uc)s%(d)s. 2) Para virar dependente desta "
            "família, cancele o contrato dele em \"Alterar dependentes ou editar contrato\"%(s)s. 3) "
            "Concluído o "
            "cancelamento, ele fica livre e pode ser incluído aqui. Ou tire do pedido e siga sem "
            "ele.", n=pessoa.name, uc=titular.numero_identificacao or "-",
            d=(self.env._(", com os dependentes %s", nomes) if nomes else
               self.env._(", sem dependentes")),
            s=(self.env._(" (os dependentes dele saem junto)") if nomes else ""))

    def action_gz_usar_cadastro_existente(self):
        """"Usar o cadastro existente" (2611a): a recepção conferiu o documento da pessoa da linha
        em "Conferir na recepção" (o CPF já é de um paciente sem família ativa) e a liga à família
        do titular, AGUARDANDO a aprovação, como o envio faz com quem é novo — o cadastro que já
        existe é usado (desarquivado, se preciso), nada é duplicado. Sem mais linhas a conferir,
        o termo de quem entrou nasce (complementar, se o principal já foi assinado) e vai ao
        titular. Acesso conferido ANTES do `sudo` (como "Tirar do pedido")."""
        self.check_access("read")
        self.adesao_id.check_access("write")
        usuario = self.env.user
        for linha in self.sudo():
            pedido = linha.adesao_id
            if pedido.estado not in PEDIDO_EM_ANDAMENTO:
                raise UserError(self.env._("Este pedido já foi encerrado."))
            pessoa, situacao, texto = linha._gz_cadastro_existente_situacao()
            if situacao != "pode":
                raise UserError(texto or self.env._(
                    "Por aqui entra só quem está em \"Conferir na recepção\" com um cadastro "
                    "existente pelo CPF."))
            linha._gz_ligar_cadastro_existente(pessoa, self.env._(
                "Cadastro existente ligado à família por %(u)s em %(q)s (conferiu o documento).",
                u=usuario.name, q=pedido._gz_agora_txt()), self.env._(
                "%(n)s: o cadastro existente (CPF) foi ligado à família por %(u)s, que conferiu o "
                "documento. Aguarda a aprovação.", n=pessoa.name, u=usuario.name),
                usuario.partner_id)
            pedido._gz_termo_dos_resolvidos(usuario)
        return True

    def _gz_ligar_cadastro_existente(self, pessoa, motivo, nota, autor=None):
        """Liga o paciente que JÁ existe (pelo CPF) à família do titular do pedido, AGUARDANDO a
        aprovação, como o envio faz com quem é novo — sem duplicar o cadastro (desarquiva, se
        preciso). O ponto único do "Usar o cadastro existente" (recepção) e da ligação automática
        no envio (2611b). Devolve o vínculo. Sem conferência de acesso: quem chama confere."""
        self.ensure_one()
        linha = self.sudo()
        pedido = linha.adesao_id
        Vinculo = self.env["gz.clinica.paciente.convenio"].sudo()
        titular_vinculo = pedido.titular_vinculo_id
        if not titular_vinculo:
            raise UserError(self.env._("O pedido ainda não tem o contrato do titular."))
        pessoa = pessoa.sudo()
        if not pessoa.active:
            pessoa.active = True
        completar = {campo: linha[chave] for campo, chave in (
            ("gz_nome_mae", "nome_mae"), ("gz_nome_pai", "nome_pai"))
            if linha[chave] and not pessoa[campo]}
        if completar:
            pessoa.write(completar)
        vals = {"paciente_id": pessoa.id, "convenio_id": titular_vinculo.convenio_id.id,
                "tipo_titularidade": "dependente", "titular_id": titular_vinculo.paciente_id.id,
                "numero_identificacao": titular_vinculo.numero_identificacao,
                "ativo": False, "aguardando_aprovacao": True}
        if "uc_id" in Vinculo._fields and titular_vinculo.uc_id:
            vals["uc_id"] = titular_vinculo.uc_id.id
        vinculo = Vinculo.create(vals)
        Indicacao = self.env["gz.clinica.indicacao"].sudo()
        # quem já existe pode já ter a indicação (um pedido anterior): uma por pessoa e empresa
        # (`gz_clinica_indicacao_indicado_unico`) — a primeira fica
        if not Indicacao.search_count([("indicado_id", "=", pessoa.id),
                                       ("company_id", "=", self.env.company.id)]):
            Indicacao.create({
                "indicador_id": titular_vinculo.paciente_id.id, "indicado_id": pessoa.id,
                "tipo": "dependente", "origem": "autoatendimento", "estado": "registrada"})
        linha.write({"situacao": "aguardando", "partner_id": pessoa.id, "vinculo_id": vinculo.id,
                     "motivo": motivo[:250]})
        pedido.vinculo_ids = [(4, vinculo.id)]
        pedido.message_post(body=nota, author_id=(autor or self.env.ref("base.partner_root")).id,
                            message_type="comment", subtype_xmlid="mail.mt_note")
        return vinculo

    def _gz_bate_com_o_cadastro(self, pessoa):
        """2611b (D1): o nome e o nascimento digitados são os do cadastro que já existe? Nome pelas
        palavras significativas (sem acento, conectivos e iniciais: `tokens_do_nome`), o mesmo
        conjunto dos dois lados; nascimento igual e preenchido nos dois."""
        self.ensure_one()
        from odoo.addons.gz_clinica.models.uc import tokens_do_nome
        nome = tokens_do_nome(self.nome)
        return bool(nome) and nome == tokens_do_nome(pessoa.name) \
            and bool(self.data_nascimento) and self.data_nascimento == pessoa.data_nascimento

    def _gz_paciente_do_cpf(self):
        """O paciente, ativo ou ARQUIVADO, com o CPF desta linha (o CPF de paciente é único:
        `gz_clinica`, `_check_cpf_unico_paciente`), ou vazio — pela mesma comparação de dígitos
        de `_gz_ja_cadastrado`."""
        self.ensure_one()
        Partner = self.env["res.partner"].sudo().with_context(active_test=False)
        digitos = so_digitos(self.cpf)
        if len(digitos) != 11:
            return Partner.browse()
        Partner.flush_model(["vat", "is_paciente", "is_company"])
        self.env.cr.execute("""
            SELECT id FROM res_partner
             WHERE is_paciente = TRUE AND COALESCE(is_company, FALSE) = FALSE
               AND vat IS NOT NULL AND regexp_replace(vat, '\\D', '', 'g') = %s
             ORDER BY id LIMIT 1""", (digitos,))
        achado = self.env.cr.fetchone()
        return Partner.browse(achado[0]) if achado else Partner.browse()

    def _gz_resolver_ja_na_familia(self):
        """Na aprovação (A2): a linha em "Conferir na recepção" cuja pessoa (pelo CPF) a recepção
        já ligou à família do titular — vínculo de dependente ATIVO, do mesmo titular, no mesmo
        convênio — entra como incluída, com o cadastro existente; nada é criado. Devolve essas
        linhas."""
        Vinculo = self.env["gz.clinica.paciente.convenio"].sudo()
        feitas = self.browse()
        for linha in self.sudo().filtered(lambda l: l.situacao == "conferencia"):
            pedido = linha.adesao_id
            convenio = pedido.titular_vinculo_id.convenio_id
            pessoa = linha._gz_paciente_do_cpf()
            if not (pessoa.active and convenio and pedido.titular_id):
                continue
            vinculo = Vinculo.search([
                ("paciente_id", "=", pessoa.id), ("titular_id", "=", pedido.titular_id.id),
                ("convenio_id", "=", convenio.id), ("tipo_titularidade", "=", "dependente"),
                ("ativo", "=", True)], limit=1)
            if not vinculo:
                continue
            linha.write({"situacao": "incluido", "partner_id": pessoa.id, "vinculo_id": vinculo.id,
                         "motivo": self.env._("Já está na família: a recepção ligou o cadastro "
                                              "existente.")})
            # A filiação do pedido COMPLETA o cadastro que já existia, na aprovação (1910b): só o
            # campo vazio — o que o cadastro já tem não é sobrescrito pelo que veio do site.
            completar = {campo: linha[chave] for campo, chave in (
                ("gz_nome_mae", "nome_mae"), ("gz_nome_pai", "nome_pai"))
                if linha[chave] and not pessoa[campo]}
            if completar:
                pessoa.write(completar)
            feitas |= linha
        return feitas

    def _gz_reativar_do_encerrado(self, pedido):
        """A família que recomeça (A2; S22 da auditoria funcional de 17/10/2026): a linha cuja
        pessoa (pelo CPF) foi ARQUIVADA quando um pedido do MESMO titular foi encerrado — a
        decisão 6 arquiva com o CPF, para ser reversível — volta para a família em vez de cair em
        "Conferir na recepção": o cadastro é desarquivado (com os dados digitados agora), o
        vínculo daquele pedido — do mesmo titular e convênio, que nunca foi ativado — volta a
        aguardar a aprovação, e a indicação cancelada volta a "registrada". É o mesmo estado em
        que a primitiva do `gz_clinica` (`_gz_incluir_dependentes`, `ativo=False`) deixa quem
        entra — ela só sabe CRIAR o cadastro (o CPF repetido seria recusado), e o desarquivar do
        `gz_clinica` (`_gz_desarquivar_quem_voltou`) só age ao ATIVAR o vínculo, tarde para o
        termo e a conferência; as regras do plano valem ao aprovar, como sempre. O limite do plano conta já
        (`_gz_excede_limite`): passou, vai para a conferência com esse motivo.

        Devolve (linhas tratadas, vínculos que voltaram a aguardar, motivos)."""
        registro = pedido.sudo()
        Vinculo = self.env["gz.clinica.paciente.convenio"].sudo()
        nada = (self.browse(), Vinculo.browse(), [])
        titular = registro.titular_id
        convenio = registro.titular_vinculo_id.convenio_id
        if not (self and titular and convenio):
            return nada
        Linha = self.sudo()
        # 29/10/2026 (dono, AUT/2026/00247 → 00249): o MESMO titular pelo CPF — o cadastro errado
        # (nome trocado, CPF do titular certo) que o encerramento arquivou também conta
        titulares = registro._gz_titulares_pelo_cpf()
        achados = []
        for linha in Linha:
            pessoa = linha._gz_paciente_do_cpf()
            if not pessoa or pessoa.active:
                continue
            anterior = Linha.search([
                ("partner_id", "=", pessoa.id), ("adesao_id", "!=", registro.id),
                ("adesao_id.estado", "=", "cancelada"),
                ("adesao_id.titular_id", "in", titulares.ids),
                ("vinculo_id", "!=", False)], order="id desc", limit=1)
            vinculo = anterior.vinculo_id
            if not (vinculo and vinculo.paciente_id == pessoa and vinculo.titular_id in titulares
                    and vinculo.convenio_id == convenio
                    and vinculo.tipo_titularidade == "dependente"
                    and not vinculo.ativo and not vinculo.aguardando_aprovacao):
                continue
            achados.append((linha, pessoa, vinculo, anterior.adesao_id))
        if not achados:
            return nada
        linhas = Linha.browse([linha.id for linha, _p, _v, _a in achados])
        excesso = registro._gz_excede_limite(len(achados))
        if excesso:
            linhas.write({"situacao": "conferencia", "motivo": excesso})
            return linhas, Vinculo.browse(), [excesso]
        Indicacao = self.env["gz.clinica.indicacao"].sudo()
        vinculos = Vinculo.browse()
        for linha, pessoa, vinculo, anterior in achados:
            dados = linha._gz_pessoa()
            contato = {"active": True, "name": dados["nome"],
                       "data_nascimento": dados["data_nascimento"]}
            # A filiação digitada agora (1910b), como os outros dados: o cadastro é o que o pedido
            # anterior criou e nunca foi aprovado; o termo sai com ela.
            for campo, chave in (("gz_nome_mae", "nome_mae"), ("gz_nome_pai", "nome_pai")):
                if dados[chave]:
                    contato[campo] = dados[chave]
            if dados["sexo"]:
                contato["sexo"] = dados["sexo"]
            if dados["foto"]:
                contato["image_1920"] = dados["foto"]
            pessoa.write(contato)
            mudar = {"aguardando_aprovacao": True}
            if vinculo.titular_id != titular:
                # era do cadastro errado do mesmo CPF: passa para o titular certo, com a UC dele
                mudar.update({"titular_id": titular.id, "numero_identificacao":
                              registro.titular_vinculo_id.numero_identificacao})
            vinculo.write(mudar)
            linha.write({"situacao": "aguardando", "partner_id": pessoa.id, "vinculo_id": vinculo.id,
                         "motivo": False})
            Indicacao.search([("indicado_id", "=", pessoa.id), ("indicador_id", "=", titular.id),
                              ("estado", "=", "cancelada")]).write({"estado": "registrada"})
            pessoa.message_post(body=self.env._(
                "Desarquivado: a família refez o pedido (%(p)s) depois do encerramento do pedido "
                "%(a)s, e o cadastro volta à família, aguardando a aprovação.",
                p=registro.name, a=anterior.name), subtype_xmlid="mail.mt_note")
            vinculos |= vinculo
        registro.vinculo_ids = [(4, vinculo.id) for vinculo in vinculos]
        registro.message_post(body=self.env._(
            "Já tinham cadastro, arquivado quando um pedido anterior da família foi encerrado: "
            "%s — desarquivado e ligado de novo à família, aguardando a aprovação.",
            ", ".join(linhas.mapped("nome"))), message_type="notification",
            subtype_xmlid="mail.mt_note", author_id=self.env.ref("base.partner_root").id)
        return linhas, vinculos, []

    def _gz_arquivar_do_cancelamento(self):
        """Pedido encerrado (decisão 6, A9): o cadastro que ESTA linha criou é arquivado — com o
        CPF, para ser reversível — quando a pessoa não tem outro vínculo (nenhum convênio além do
        deste pedido) nem consulta; a indicação ainda "registrada" é cancelada. Quem tem o vínculo
        ativo, outro vínculo, consulta ou acesso ao portal fica como está. Devolve os arquivados."""
        linhas = self.sudo().filtered(lambda l: l.partner_id and l.partner_id.active)
        Partner = self.env["res.partner"].sudo()
        if not linhas:
            return Partner
        pessoas = linhas.partner_id
        vinculos = self.env["gz.clinica.paciente.convenio"].sudo().search(
            [("paciente_id", "in", pessoas.ids)])
        com_consulta = Partner.browse([paciente.id for paciente, in self.env[
            "gz.clinica.consulta"].sudo()._read_group([("paciente_id", "in", pessoas.ids)],
                                                       ["paciente_id"])])
        arquivar = Partner
        for linha in linhas:
            pessoa, proprio = linha.partner_id, linha.vinculo_id
            if proprio.ativo or pessoa in com_consulta or pessoa.user_ids.filtered("active"):
                continue
            if vinculos.filtered(lambda v, p=pessoa, mesmo=proprio: v.paciente_id == p and v != mesmo):
                continue
            arquivar |= pessoa
        if not arquivar:
            return arquivar
        self.env["gz.clinica.indicacao"].sudo().search(
            [("indicado_id", "in", arquivar.ids), ("estado", "=", "registrada")]
        ).write({"estado": "cancelada"})
        arquivar.write({"active": False})
        pedidos = {linha.partner_id.id: linha.adesao_id.name for linha in linhas}
        for pessoa in arquivar:
            pessoa.message_post(body=self.env._(
                "Arquivado: o pedido %s do autoatendimento foi encerrado, e este cadastro não tem "
                "outro vínculo nem consulta. O CPF e o histórico ficam; desarquive se precisar.",
                pedidos.get(pessoa.id, "")), subtype_xmlid="mail.mt_note")
        return arquivar


class ResPartnerFiliacaoNoPedido(models.Model):
    """F1-B3 da auditoria funcional da 1910b (FF2, 19/10/2026): "Conferir na recepção" — a pessoa
    já era paciente, a família digitou os dois nomes no pedido (aba Dependentes) e a recusa do
    balcão não dizia isso: a recepção redigitava às cegas. O cadastro continua sem mudar antes da
    aprovação (decisão 4 da f1); a recusa só diz ONDE estão os nomes, sem repeti-los."""
    _inherit = "res.partner"

    def _gz_filiacao_onde_informada(self):
        texto = super()._gz_filiacao_onde_informada()
        pedidos = self._gz_pedidos_com_filiacao()
        if not pedidos:
            return texto
        numeros = _juntar_nomes(pedidos.mapped("name"))
        frase = (self.env._("A família informou os dois nomes no pedido %s, aba Dependentes.",
                            numeros) if len(pedidos) == 1 else
                 self.env._("A família informou os dois nomes nos pedidos %s, aba Dependentes.",
                            numeros))
        return ("%s %s" % (texto, frase)).strip()

    def _gz_pedidos_com_filiacao(self):
        """Os pedidos ABERTOS do autoatendimento em que esta pessoa está em "Conferir na recepção"
        com os dois nomes digitados — a pessoa da linha pelo critério da conferência
        (`_gz_paciente_do_cpf`). Só o que o usuário vê: a busca é a dele (as regras por empresa do
        pedido e da linha, `security/regras.xml`), e quem não lê o autoatendimento não recebe nada."""
        self.ensure_one()
        Pedido = self.env["gz.clinica.adesao"]
        Linha = self.env["gz.clinica.adesao.dependente"]
        digitos = so_digitos(self.sudo().vat)
        if len(digitos) != 11 or not (Pedido.has_access("read") and Linha.has_access("read")):
            return Pedido
        formatado = "%s.%s.%s-%s" % (digitos[:3], digitos[3:6], digitos[6:9], digitos[9:])
        linhas = Linha.search([
            ("situacao", "=", "conferencia"), ("adesao_id.estado", "in", PEDIDO_EM_ANDAMENTO),
            ("cpf", "in", (digitos, formatado)),
            ("nome_mae", "!=", False), ("nome_pai", "!=", False)], order="id desc", limit=20)
        return linhas.filtered(lambda linha: linha._gz_paciente_do_cpf() == self).adesao_id


class ResUsersConferencia(models.Model):
    _inherit = "res.users"

    def _gz_conferencia_conferir_unidades(self, carga=False):
        """A4 (decisão do dono, 17/10/2026; auditoria funcional, S15): a conferência vale para as
        unidades marcadas no usuário — pode ser mais de uma (a secretária que cobre as férias de
        outra). Quem decide o que ela vê e aprova são as regras por empresa (pedido, linhas,
        mensagens, envios, vínculos, contatos: `security/regras.xml`), sobre as Empresas permitidas
        dela; o Whats MKT e o gateway MCP continuam fechados (regras que negam).

        Substitui a trava "uma empresa só". O que precisa ser coerente é o RESPONSÁVEL: quem tem
        a conferência e é responsável de uma unidade (recebe a tarefa, a notificação e o WhatsApp
        dos pedidos de lá) tem essa unidade em Empresas permitidas — senão abre o link do aviso e
        toma "acesso negado". Vale para qualquer usuário com o grupo (o administrador incluído) e é
        conferido por todos os lados da relação: usuário, grupo e empresa.

        `carga` (`gz_na_carga_do_modulo`, avaliado por quem dispara a restrição, ANTES de
        qualquer `sudo`): a carga dos dados de um módulo — aí a incoerência vira aviso no log."""
        grupo = self.env.ref("gz_clinica_adesao.group_conferencia", raise_if_not_found=False)
        if not grupo:
            return
        usuarios = self.sudo().filtered(lambda u: u.active and grupo in u.all_group_ids)
        if not usuarios:
            return
        unidades = self.env["res.company"].sudo().search(
            [("gz_adesao_responsavel_ids", "in", usuarios.ids)])
        for usuario in usuarios:
            faltam = unidades.filtered(lambda e, u=usuario: u in e.gz_adesao_responsavel_ids
                                       and e not in u.company_ids)
            if faltam:
                texto = self.env._(
                    "%(u)s é responsável pelo autoatendimento de %(e)s, mas não tem %(e)s em "
                    "Empresas permitidas: como Conferência da unidade, não abriria os pedidos de "
                    "lá. Marque %(e)s nas Empresas permitidas de %(u)s (Definições → Usuários e "
                    "empresas → Usuários) ou tire %(u)s dos Responsáveis de %(e)s (Definições → "
                    "Contratos → Autoatendimento do convênio — avisos para a equipe).",
                    u=usuario.name, e=", ".join(faltam.mapped("name")))
                if carga:
                    # Carga dos dados de um módulo (`-u`/`-i`: `convert.py` põe `install_mode`):
                    # o XML regrava o grupo (`implied_ids`) sem mudar ninguém de lugar, e a
                    # configuração que já estava incoerente antes desta regra (S15) abortaria o
                    # deploy inteiro. Permissão é do dono, na tela (decisão da post-30): aqui só
                    # o aviso no log; a próxima gravação pela tela recusa (integração INTC1).
                    _logger.warning("GZ Autoatendimento (carga do módulo): %s", texto)
                    continue
                raise ValidationError(texto)

    @api.constrains("group_ids", "company_ids")
    def _check_gz_conferencia_unidades(self):
        """Pelo USUÁRIO: ganhou a conferência sendo responsável de uma unidade que não tem, ou
        perdeu a empresa de uma unidade de que é responsável."""
        self._gz_conferencia_conferir_unidades(carga=gz_na_carga_do_modulo(self.env))


class ResGroupsConferencia(models.Model):
    _inherit = "res.groups"

    def _gz_conferencia_conferir_usuarios(self):
        """Os usuários que, por estes grupos, têm a conferência (direto ou por um grupo que a
        implica) passam pela coerência de `res.users` (A4)."""
        grupo = self.env.ref("gz_clinica_adesao.group_conferencia", raise_if_not_found=False)
        if not grupo:
            return
        carga = gz_na_carga_do_modulo(self.env)
        grupos = self.sudo().filtered(lambda g: grupo in g.all_implied_ids)
        grupos.all_user_ids._gz_conferencia_conferir_unidades(carga=carga)

    @api.constrains("user_ids")
    def _check_gz_conferencia_unidades_grupo(self):
        """Pelo GRUPO (achado 4 da auditoria de 16/10/2026, mantido na A4): a restrição de
        `res.users` não dispara quando o usuário entra no grupo pelo grupo (`user_ids`, e
        `all_user_ids`, cujo inverso grava `user_ids`)."""
        self._gz_conferencia_conferir_usuarios()

    @api.constrains("implied_ids", "implied_by_ids")
    def _check_gz_conferencia_unidades_hierarquia(self):
        """...nem quando um grupo passa a implicar a conferência e leva os usuários dele junto. A
        hierarquia dos grupos fica em cache (`_get_group_definitions`), que o `write` do núcleo
        limpa só DEPOIS das restrições: limpa antes de ler, como `_check_disjoint_groups`."""
        self.env.registry.clear_cache("groups")
        self._gz_conferencia_conferir_usuarios()


class ResCompanyConferencia(models.Model):
    _inherit = "res.company"

    @api.constrains("gz_adesao_responsavel_ids", "user_ids")
    def _check_gz_conferencia_unidades_empresa(self):
        """Pela UNIDADE (A4): salvar como responsável (Definições, ou a própria empresa) um usuário
        da conferência que não tem a unidade é recusado com o caminho certo; tirar a unidade de um
        responsável pelo lado da empresa (`user_ids`) também."""
        self.sudo().gz_adesao_responsavel_ids._gz_conferencia_conferir_unidades(
            carga=gz_na_carga_do_modulo(self.env))


class PacienteConvenioPedidosAbertos(models.Model):
    """O2A (obra 2011, onda 2 — C7/BUG-04, ODO-9): o titular saiu → o pedido aberto da família (o
    do site e o do balcão, "Editar contrato") é encerrado com o motivo "contrato cancelado". Antes
    ficava "pendente": a aprovação recusava depois com a mensagem técnica da família, e o pedido
    velho travava o "Contrato novo" do mesmo CPF (`_gz_em_curso`)."""
    _inherit = "gz.clinica.paciente.convenio"

    @api.private
    def _gz_pedidos_abertos_da_familia(self):
        self.ensure_one()
        return self.env["gz.clinica.adesao"].sudo().search([
            ("titular_vinculo_id", "=", self.id),
            ("estado", "not in", ("concluida", "cancelada"))], order="id")

    @api.private
    def _gz_abertos_da_familia(self):
        frases = super()._gz_abertos_da_familia()
        estados = dict(self.env["gz.clinica.adesao"]._fields["estado"].selection)
        for pedido in self._gz_pedidos_abertos_da_familia():
            frases.append(self.env._("pedido %(n)s (%(e)s)", n=pedido.name or "",
                                     e=estados.get(pedido.estado, pedido.estado)))
        return frases

    @api.private
    def _gz_encerrar_abertos_da_familia(self, motivo, vinculos=None):
        """Encerra os pedidos abertos (`_gz_encerrar`: os pendentes deixam de aguardar, os termos
        não assinados são cancelados, nada se apaga). Sem aviso ao associado pelo WhatsApp: quem
        cancelou o contrato está sendo atendido; o motivo fica no pedido."""
        frases = super()._gz_encerrar_abertos_da_familia(motivo, vinculos=vinculos)
        texto = self.env._("Encerrado: %s.", motivo)
        for pedido in self._gz_pedidos_abertos_da_familia():
            if vinculos is not None and not ((pedido.termo_ids | pedido.contrato_id)
                                             .dependente_vinculo_ids & vinculos):
                continue        # R2 (E5): só o pedido cujo termo toca quem mudou de família
            try:
                with self.env.cr.savepoint():
                    pedido._gz_encerrar(texto, momento="cancelado", avisar=False)
                frases.append(self.env._("pedido %s encerrado", pedido.name or ""))
            except Exception as erro:  # noqa: BLE001 — o cancelamento do contrato não para aqui
                _logger.info("GZ autoatendimento: pedido %s não encerrado no cancelamento: %s",
                             pedido.name, erro)
                frases.append(self.env._("pedido %(n)s NÃO encerrado (%(e)s): encerre à mão",
                                         n=pedido.name or "", e=erro))
        return frases
