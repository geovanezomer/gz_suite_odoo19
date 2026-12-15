# -*- coding: utf-8 -*-
"""A Gestão de Contratos por unidade: a chave e as dicas (F17).

* **Chave "Gestão de Contratos ligada"** (guia §3, item 9): a unidade só aparece para a recepcionista
  com ela ligada. Desligada (o padrão ao instalar), a área não mostra nada daquela unidade — é como
  se ela não estivesse marcada no usuário. Depois de em uso, desliga-se por aqui; não se desinstala o
  módulo (o registro de acessos é prova).
* **Dicas perto do rodapé** (F17, pedido do dono de 21/10/2026 23:16: "às vezes o básico precisa ser
  dito"): uma por aba e uma na conferência, editáveis por unidade como as mensagens ao associado;
  em branco, o texto padrão (o do protótipo, R2: completo, com as dicas do relatório e do contrato).
"""
import logging
import re

from odoo import api, fields, models
from odoo.exceptions import ValidationError

from .res_users import GRUPO_RECEPCAO

_logger = logging.getLogger(__name__)

#: Os textos padrão das dicas: EXATAMENTE os do protótipo "Gestão de Contratos" (21/10/2026, textos
#: aprovados pelo dono). R2: com os botões do R2 ("Algo não confere…", "Baixar contrato (PDF)", registrar
#: a ligação) e as duas dicas novas (relatório e Contrato de Dependentes). A de Resolvidos cita
#: "Editar contrato", que chega no R3 (DECISÃO A VALIDAR nas notas da FR2).
DICAS_PADRAO = {
    "conferir": "comece pelos pedidos com prazo vencido (em vermelho). Abra a foto, compare item "
                "por item e só aprove se tudo conferir. Ficou em dúvida? Use \"Algo não "
                "confere…\": informe o motivo e acrescente instruções sobre os dados que precisa "
                "para concluir.",
    # 27/10 (FR15): o Esperando agora é o que AINDA NÃO foi assinado
    "esperando": "esses pedidos ainda não foram assinados. Se alguém desta lista aparecer no "
                 "balcão, aproveite: imprima para assinar no papel e tire as fotos na hora. O "
                 "pedido parado além do prazo da unidade vai sozinho para a aba \"Ligar\".",
    "ligar": "aqui é você quem procura o associado, sem esperar ele chamar: a mensagem não "
             "chegou, ou o pedido está parado além do prazo. Ligue, siga o roteiro com calma e "
             "registre como foi. Não atendeu? Ele volta amanhã para você tentar de novo.",
    "resolvidos": "se o associado pedir uma cópia, use \"Baixar contrato (PDF)\". Precisa incluir "
                  "um dependente ou corrigir um dado de um contrato aprovado? Use \"Editar "
                  "contrato\": vira um aditivo e ele assina de novo pelo celular.",
    # obra 0811 · REL (D-V6/D-V7, item 2): os três relatórios, "Baixar" e o "Sim, enviei"
    "relatorio": "este é o relatório que você envia à cooperativa: o de inclusão autoriza o débito "
                 "na conta de luz; os de exclusão e cancelamento param a cobrança. Escolha o "
                 "relatório e o período e baixe o PDF. Ele já sai pronto, só anexar no e-mail. "
                 "Depois de enviar, responda \"Sim\" ao \"Já enviou?\": baixar não conta como "
                 "envio. Mande só "
                 "para o e-mail oficial da cooperativa, nunca por WhatsApp pessoal.",
    "conferencia": "clique em cada item do checklist: o que você precisa comparar fica destacado "
                   "na foto e nos dados. A conta de luz tem que estar no nome do titular. Na "
                   "dúvida, fale com o gestor antes de aprovar.",
    # obra 0811 · REL (O5; antes FR11 "só os exportados"): "quem fez o quê" da unidade
    "auditoria": "aqui fica quem fez o quê na unidade: quem aprovou, devolveu, editou ou encerrou "
                 "um pedido e quem marcou um relatório como enviado ao convênio. Escolha a ação e o "
                 "período; para guardar, use \"Exportar\".",
    "contrato": "digite os nomes exatamente como estão no documento e confira o celular com a "
                "pessoa: é para ele que vai o link de assinatura. Se ela estiver aqui, já tire as "
                "fotos da conta de luz e do documento; assim o contrato fica pronto para aprovar "
                "na hora.",
}
#: o trecho em negrito da dica do relatório (como no protótipo)
DICA_NEGRITO = "Ele já sai pronto, só anexar no e-mail."
#: o texto padrão do "Conversar no WhatsApp" (protótipo); {nome}, {unidade} e {pedido}
WHATSAPP_PADRAO = ("Olá {nome}, aqui é da recepção da {unidade}. Estamos conferindo o seu cadastro "
                   "({pedido}). Posso ajudar em algo?")
VARIAVEIS_WHATSAPP = ("nome", "unidade", "pedido")
DICAS = tuple(DICAS_PADRAO)
DICA_MAX = 600
#: Obra 2811 (F4.2, ODO-5): as dicas que a UNIDADE escreve. Só a do "Para conferir" — as cinco
#: unidades a escreveram na produção (28/11). As outras sete estavam em branco nas cinco e viraram
#: constante da suíte (o texto de `DICAS_PADRAO`): o campo fica, o valor gravado é ignorado e logado.
DICAS_DA_UNIDADE = ("conferir",)
#: (empresa, chave) já logadas neste processo (o log do valor ignorado sai uma vez, não a cada tela)
_DICAS_IGNORADAS_LOGADAS = set()


class ResCompanyRecepcao(models.Model):
    _inherit = "res.company"

    gz_rc_ligada = fields.Boolean(
        "Gestão de Contratos ligada", default=False,
        help="Ligada: a recepcionista desta unidade (usuário portal com o grupo \"Gestão de "
             "Contratos (recepção)\" e esta unidade marcada) vê os pedidos daqui em "
             "/recepcao/contratos. Desligada: a área não mostra nada desta unidade. Depois de em "
             "uso, desligue por aqui; não desinstale o módulo (o registro de acessos é prova).")
    gz_rc_dica_conferir = fields.Text(
        "Dica: Para conferir",
        help="O texto da dica perto do rodapé da aba \"Para conferir\". Em branco: o padrão.")
    gz_rc_dica_esperando = fields.Text(
        "Dica: Esperando o associado",
        help="O texto da dica perto do rodapé da aba \"Esperando o associado\". Em branco: o "
             "padrão.")
    gz_rc_dica_ligar = fields.Text(
        "Dica: Ligar", help="O texto da dica perto do rodapé da aba \"Ligar\". Em branco: o padrão.")
    gz_rc_dica_resolvidos = fields.Text(
        "Dica: Concluídos",
        help="O texto da dica perto do rodapé da aba \"Concluídos\". Em branco: o padrão.")
    gz_rc_dica_conferencia = fields.Text(
        "Dica: Conferência",
        help="O texto da dica perto do rodapé da tela de conferência do pedido. Em branco: o "
             "padrão.")
    gz_rc_dica_relatorio = fields.Text(
        "Dica: Relatório de inclusão",
        help="O texto da dica perto do rodapé da aba \"Relatório de inclusão\". Em branco: o "
             "padrão.")
    gz_rc_dica_auditoria = fields.Text(
        "Dica: Auditoria",
        help="O texto da dica perto do rodapé da aba \"Auditoria\". Em branco: o padrão.")
    gz_rc_dica_contrato = fields.Text(
        "Dica: Contrato de Dependentes",
        help="O texto da dica perto do rodapé da tela \"Contrato de Dependentes\". Em branco: o "
             "padrão.")
    gz_rc_whatsapp_texto = fields.Text(
        "Texto do \"Conversar no WhatsApp\"",
        help="O texto que já vem escrito quando a recepcionista toca em \"Conversar no WhatsApp\" "
             "na conferência. Variáveis: {nome} (primeiro nome do titular), {unidade} e {pedido} "
             "(o número). Em branco: o padrão.")

    @api.constrains(*("gz_rc_dica_%s" % chave for chave in DICAS))
    def _check_gz_rc_dicas(self):
        for empresa in self:
            for chave in DICAS:
                texto = (empresa["gz_rc_dica_%s" % chave] or "").strip()
                if len(texto) > DICA_MAX:
                    raise ValidationError(self.env._(
                        "A dica \"%(c)s\" tem %(n)s caracteres; o limite é %(m)s.",
                        c=empresa._fields["gz_rc_dica_%s" % chave].string, n=len(texto),
                        m=DICA_MAX))

    @api.constrains("gz_rc_whatsapp_texto")
    def _check_gz_rc_whatsapp_texto(self):
        for empresa in self:
            texto = empresa.gz_rc_whatsapp_texto or ""
            if len(texto) > DICA_MAX:
                raise ValidationError(self.env._(
                    "O texto do WhatsApp tem %(n)s caracteres; o limite é %(m)s.", n=len(texto),
                    m=DICA_MAX))
            desconhecidas = set(re.findall(r"\{(\w+)\}", texto)) - set(VARIAVEIS_WHATSAPP)
            if desconhecidas:
                raise ValidationError(self.env._(
                    "Variável desconhecida no texto do WhatsApp: %(v)s. Use {nome}, {unidade} ou "
                    "{pedido}.", v=", ".join("{%s}" % v for v in sorted(desconhecidas))))

    @api.constrains("gz_adesao_responsavel_ids")
    def _check_gz_rc_responsavel_interno(self):
        """O responsável pelo autoatendimento recebe atividade e link do backend (/odoo/…): a
        recepcionista da área é usuário PORTAL e não abre o backend (parecer 06 §3.3)."""
        grupo = self.env.ref(GRUPO_RECEPCAO, raise_if_not_found=False)
        if not grupo:
            return
        for empresa in self:
            if empresa.sudo().gz_adesao_responsavel_ids & grupo.sudo().all_user_ids:
                raise ValidationError(self.env._(
                    "Quem tem a Gestão de Contratos (usuário portal) não pode ser responsável "
                    "pelos pedidos do site da unidade: o responsável recebe tarefas e links do Odoo."))

    def _gz_rc_dica(self, chave):
        """O texto da dica `chave` nesta unidade: o da unidade (só as `DICAS_DA_UNIDADE`), ou o
        padrão. Obra 2811 (F4.2): nas outras, o texto gravado é ignorado (o campo fica)."""
        self.ensure_one()
        gravado = (self.sudo()["gz_rc_dica_%s" % chave] or "").strip()[:DICA_MAX]
        if chave in DICAS_DA_UNIDADE:
            return gravado or DICAS_PADRAO[chave]
        if gravado and (self.id, chave) not in _DICAS_IGNORADAS_LOGADAS:
            _DICAS_IGNORADAS_LOGADAS.add((self.id, chave))
            _logger.info("Gestão de Contratos: a dica %r de %s está gravada e é ignorada (obra "
                         "2811, F4.2: constante da suíte).", chave, self.name)
        return DICAS_PADRAO[chave]

    def _gz_rc_dica_partes(self, chave):
        """(antes, negrito, depois) da dica `chave`: o trecho do protótipo em negrito, quando o texto
        o tiver."""
        texto = self._gz_rc_dica(chave)
        if DICA_NEGRITO in texto:
            antes, depois = texto.split(DICA_NEGRITO, 1)
            return antes, DICA_NEGRITO, depois
        return texto, "", ""

    def _gz_rc_whatsapp(self, nome, pedido):
        """O texto do "Conversar no WhatsApp" desta unidade para `nome` (primeiro nome) e o pedido."""
        self.ensure_one()
        from odoo.addons.gz_clinica_adesao.models.mensagens import gz_adesao_formatar
        from odoo.addons.gz_clinica_adesao.models.pagina_parados import _texto_whatsapp
        texto = (self.sudo().gz_rc_whatsapp_texto or "").strip() or WHATSAPP_PADRAO
        return _texto_whatsapp(gz_adesao_formatar(texto, {
            "nome": nome or "", "unidade": self._gz_adesao_nome_unidade(), "pedido": pedido or ""}))
