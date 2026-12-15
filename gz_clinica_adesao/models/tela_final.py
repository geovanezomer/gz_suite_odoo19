# -*- coding: utf-8 -*-
"""A tela do fim: depois de enviar, de salvar a alteração e de assinar (AD2W, 15/10/2026).

Uma fonte só (decisao_admin §2.9; parecer UIX, princípio 1): o servidor monta a tela e o MESMO
conteúdo serve o snippet (JSON de `/adesao/api/enviar` e de `/adesao/api/pedido/salvar`, que o
`gz_adesao.js` só desenha) e a página de conclusão do gz_sign (QWeb
`gz_clinica_adesao.tela_final`, por `gz.sign.request.gz_adesao_aviso_conclusao` — ajudante do QWeb,
`@api.private` desde a onda a4: fora do RPC).

O que se configura por unidade (Mensagens ao associado): o título e o texto dos momentos com
tela — `recebido` ("Falta só assinar") e `em_aprovacao` ("… enviado para aprovação"). O resto vem
do pedido e não se edita (deixar editar seria deixar a tela mentir sobre o processo): número,
passos, prazo, o que falta, botões e a recepção DESTA unidade (`res.company._gz_adesao_recepcao`,
nunca a de outra: A8).

Regras:
* a variante sai do que falta fazer, não do `estado`: termo `enviado` a assinar → "assinar", com
  o botão (corrige o caso misto: `pendente` com termo esperando, A6); nada a assinar →
  "aprovacao"; pedido concluído ou cancelado → "encerrado"; inclusão com troca de celular ainda
  não confirmada pela equipe → "confirmar" (1710c, C1-1: momento `troca_celular`, sem o nome do
  cadastro e sem o botão de indicar — o link de indicação mostra o nome de quem indica);
* mostrar a tela nunca gera link pessoal nem de retomada: as variáveis de link valem "" na tela
  (a validação ao salvar já as recusa);
* nem link de documentos (INTA2, 16/10/2026): o botão "Enviar os documentos agora" leva um
  BILHETE assinado (HMAC com o segredo do banco e o id do pedido; nada gravado), que vale
  `BILHETE_DOCS_MIN` minutos. Antes, cada montagem da tela (cada recarga da página do gz_sign,
  cada salvar) ocupava uma das 10 vagas de `docs_tokens` e, na 11ª, tirava da lista o link que
  tinha ido pelo WhatsApp;
* e o clique também não cria link (achado 9 da auditoria de 16/10/2026): a rota
  `/adesao/documentos/agora/<id>/<bilhete>` abre a página de documentos com o PRÓPRIO bilhete
  como credencial e recebe as fotos que faltam (`_gz_tela_bilhete_ok`,
  `_gz_tela_receber_documentos`). Na integração da a2 o clique ainda gerava um link de 7 dias
  (uma vaga cada), e 10 cliques derrubavam o link da mensagem.
"""
import hmac
import re
import time
from urllib.parse import quote

from odoo import models
from odoo.exceptions import UserError

from odoo.addons.whatsapp_mkt.models.wl_provider import modo_restrito

from .adesao import so_digitos
from .edicao import ESTADOS_ABERTOS
from .mensagens import _juntar, _limpar, com_convenio, gz_adesao_formatar

#: pedido que já não anda: a tela só diz a situação
ENCERRADOS = ("concluida", "cancelada")
#: linhas que a pessoa mandou neste pedido (removidas ficam de fora)
LINHAS_DA_TELA = ("novo", "aguardando", "conferencia", "incluido")
#: o bilhete do botão "Enviar os documentos agora" vale isto (minutos) depois de a tela ser montada
BILHETE_DOCS_MIN = 60
#: o ENVIO das fotos pela página do bilhete vale mais isto (minutos): quem abriu a página no fim
#: do prazo ainda manda as fotos (foto grande em rede lenta demora)
BILHETE_DOCS_FOLGA_MIN = 15
#: o bilhete: vence em (segundos desde 1970) + "." + HMAC-SHA256 em hexadecimal
BILHETE_DOCS_RE = re.compile(r"(\d{10})\.([0-9a-f]{64})")


class GzClinicaAdesaoTelaFinal(models.Model):
    _inherit = "gz.clinica.adesao"

    def _gz_tela_final(self):
        """{"variante": "assinar"|"aprovacao"|"confirmar"|"encerrado", "titulo", "texto", "numero",
        "tipo_pedido", "prazo", "faltam": [..], "link_documentos": str|False, "assinar": bool,
        "celular_final": "1234", "recepcao": {"nome","numero","wa_link","horario"},
        "passos": [{"rotulo","estado": "feito"|"agora"|"depois", "detalhe"?}]} (§2.9), mais
        "validade" (dd/mm/aaaa do termo a assinar), "frases" (as explicações da tela, montadas
        aqui para o script não ter frase de processo) e "indicacao" (link do WhatsApp para
        indicar, só na variante "aprovacao")."""
        self.ensure_one()
        return self._gz_tela_montar()

    def _gz_tela_montar(self, com_documentos=True):
        """O corpo de `_gz_tela_final`. `com_documentos=False`: sem gerar o link de documentos
        (a tela da recusa não oferece o envio)."""
        self.ensure_one()
        registro = self.sudo()
        empresa = registro._gz_empresa()
        recepcao = empresa._gz_adesao_recepcao()
        cadastro = registro.tipo == "cadastro"
        tipo = self.env._("pré-cadastro") if cadastro else self.env._("pedido de inclusão")
        aberto = registro.estado in ESTADOS_ABERTOS
        termos = registro._gz_termos()
        falta_assinar = termos.filtered(lambda c: c.estado != "assinado") if aberto \
            else termos.browse()
        termo = registro._gz_termo_para_assinar() if aberto else termos.browse()
        alerta = registro.termo_alerta if aberto else False
        if registro.estado in ENCERRADOS:
            variante = "encerrado"
        elif aberto and registro._gz_troca_a_confirmar():
            # 1710c (C1-1): inclusão com troca de celular ainda não confirmada — sem termo e sem
            # o nome do cadastro; a tela diz que a recepção confirma antes do termo.
            variante = "confirmar"
        elif termo or falta_assinar or alerta:
            variante = "assinar"
        else:
            variante = "aprovacao"
        final = so_digitos(registro._gz_celular_do_pedido())[-4:]
        prazo = registro._gz_quando_confere() if aberto else ""
        faltam = registro._gz_faltam_documentos() if aberto else []
        # FM2 (prévia funcional): sem os documentos, a conferência não começa — nada de horário.
        espera = registro._gz_conferencia_espera_fotos() if aberto else ""
        if espera:
            prazo = espera
        link_documentos = False
        if faltam and cadastro and com_documentos:
            # O bilhete, não o link: montar a tela não ocupa vaga de `docs_tokens` (INTA2).
            link_documentos = registro._gz_tela_bilhete_documentos()
        validade = termo.request_id.validade.strftime("%d/%m/%Y") \
            if termo and termo.request_id.validade else ""

        momento = None
        if variante == "encerrado":
            situacao = registro._gz_situacao_publica()
            titulo, texto = situacao["titulo"], situacao["texto"]
        else:
            momento = {"assinar": "recebido", "confirmar": "troca_celular"}.get(
                variante, "em_aprovacao")
            config = empresa._gz_adesao_mensagem(momento)
            valores = registro._gz_tela_valores(momento)
            if espera:
                valores["prazo"] = espera
            titulo = _limpar(gz_adesao_formatar(config["tela_titulo"], valores))
            texto = _limpar(gz_adesao_formatar(config["tela_texto"], valores))

        return {
            "variante": variante,
            "titulo": titulo,
            "texto": texto,
            "numero": registro.name or "",
            "tipo_pedido": tipo,
            "prazo": prazo,
            "faltam": faltam,
            "link_documentos": link_documentos,
            "assinar": bool(termo),
            "celular_final": final,
            "recepcao": {chave: recepcao[chave]
                         for chave in ("nome", "numero", "wa_link", "horario")},
            "passos": registro._gz_tela_passos(variante, termos, alerta, prazo, final,
                                               recepcao["nome"]),
            "validade": validade,
            "frases": registro._gz_tela_frases(variante, momento, termo, falta_assinar, alerta,
                                               faltam, final, validade),
            "indicacao": registro._gz_tela_indicacao() if variante == "aprovacao" else False,
        }

    # ── "Enviar os documentos agora": a página abre pelo bilhete (INTA2; achado 9) ─────
    def _gz_tela_bilhete_documentos(self):
        """O endereço do botão "Enviar os documentos agora": um bilhete deste pedido que vale
        `BILHETE_DOCS_MIN` minutos. Nada é gravado e nenhuma vaga de `docs_tokens` é ocupada —
        nem agora nem no clique: a página de documentos abre com o próprio bilhete."""
        self.ensure_one()
        vence = "%d" % (int(time.time()) + BILHETE_DOCS_MIN * 60)
        return "/adesao/documentos/agora/%s/%s.%s" % (
            self.id, vence, self._gz_hash("docs-agora:" + vence))

    def _gz_tela_bilhete_ok(self, bilhete, envio=False):
        """O bilhete abre a página de documentos deste pedido? Bem formado, deste pedido (HMAC
        com o id e o segredo do banco), no prazo — o `envio` das fotos tem
        `BILHETE_DOCS_FOLGA_MIN` a mais — e só com o pré-cadastro em andamento."""
        self.ensure_one()
        registro = self.sudo()
        achado = BILHETE_DOCS_RE.fullmatch(bilhete or "")
        if not achado:
            return False
        limite = int(achado.group(1)) + (BILHETE_DOCS_FOLGA_MIN * 60 if envio else 0)
        if limite < time.time():
            return False
        if not hmac.compare_digest(self._gz_hash("docs-agora:" + achado.group(1)),
                                   achado.group(2)):
            return False
        return registro.estado in ESTADOS_ABERTOS and registro.tipo == "cadastro"

    def _gz_tela_documentos_pedidos(self):
        """Os campos de foto que a página do bilhete pede: os que faltam no pedido — o "Ainda
        falta" da tela final (`_gz_faltam_documentos`; o verso só com o documento RG, 2010c)."""
        self.ensure_one()
        registro = self.sudo()
        return registro._gz_fotos_faltando()

    def _gz_tela_receber_documentos(self, bilhete, arquivos, tipo_documento=None):
        """Grava as fotos que chegaram pela página do bilhete (`arquivos`: {campo: base64}), com
        o mesmo aviso à equipe do link de documentos (`_gz_gravar_documentos`). True quando não
        falta mais nada."""
        self.ensure_one()
        if not self._gz_tela_bilhete_ok(bilhete, envio=True):
            raise UserError(self.env._("Este link venceu. Volte à página do seu pedido."))
        return self._gz_gravar_documentos(self._gz_tela_documentos_pedidos(), arquivos,
                                          tipo_documento)

    # ── Partes da tela ──────────────────────────────────────────────────
    def _gz_tela_valores(self, momento):
        """As variáveis do momento para a TELA: as de link valem "" — mostrar a página não pode
        gerar token (a função do link nem é chamada)."""
        self.ensure_one()
        return {chave: ("" if chave.startswith("link") else valor)
                for chave, valor in self._gz_mensagem_valores(momento).items()}

    def _gz_tela_primeiros(self, situacoes):
        """Os primeiros nomes das linhas do pedido nestas situações, capitalizados."""
        self.ensure_one()
        return [(linha.nome or "").split()[0].capitalize()
                for linha in self.sudo().dependente_ids
                if linha.situacao in situacoes and (linha.nome or "").split()]

    def _gz_tela_passos(self, variante, termos, alerta, prazo, final, unidade):
        """Os passos do processo (não editáveis), com o estado de cada um."""
        self.ensure_one()
        if variante == "encerrado":
            return []
        cadastro = self.tipo == "cadastro"
        nomes = self._gz_tela_primeiros(LINHAS_DA_TELA)
        if nomes and not cadastro:
            dados = self.env._("Dados de %s recebidos", _juntar(nomes))
        else:
            dados = self.env._("Dados recebidos")
        passos = [{"rotulo": dados, "estado": "feito"}]
        if variante == "confirmar":
            passos.append({"rotulo": self.env._("Confirmação do celular pela recepção"),
                           "detalhe": self.env._("A recepção da %s confirma a troca de número com "
                                                 "o titular.", unidade),
                           "estado": "agora"})
            passos.append({"rotulo": self.env._("Termo de inclusão assinado"), "estado": "depois"})
        elif termos or alerta:
            if cadastro:
                termo = self.env._("Termo de adesão assinado")
            else:
                termo = self.env._("Termo de inclusão assinado")
            passos.append({"rotulo": termo,
                           "estado": "agora" if variante == "assinar" else "feito"})
        detalhe = self.env._("A equipe da %s confere os dados e os documentos.", unidade)
        conferir = self._gz_tela_primeiros(("conferencia",))
        if conferir:
            detalhe += " " + self.env._(
                "A equipe vai confirmar os dados de %s antes de incluir.", _juntar(conferir))
        espera = self._gz_conferencia_espera_fotos()
        if espera:
            conferencia = self.env._("A conferência começa %s", espera)
        elif prazo:
            conferencia = self.env._("Conferência da equipe — %s", prazo)
        else:
            conferencia = self.env._("Conferência da equipe")
        passos.append({"rotulo": conferencia, "detalhe": detalhe,
                       "estado": "agora" if variante == "aprovacao" else "depois"})
        if final:
            resposta = self.env._("Resposta pelo WhatsApp, no celular terminado em ••••-%s",
                                  final)
        else:
            resposta = self.env._("Resposta pelo WhatsApp")
        passos.append({"rotulo": resposta, "estado": "depois"})
        passos.append({"rotulo": self.env._("Aprovado: é só agendar pela recepção"),
                       "estado": "depois"})
        return passos

    def _gz_tela_frases(self, variante, momento, termo, falta_assinar, alerta, faltam, final,
                        validade):
        """As explicações da tela, para o script não ter frase de processo. Só promete o que o
        processo cumpre: "está no seu WhatsApp" só quando a mensagem do momento está ligada e
        leva aquilo."""
        self.ensure_one()
        if variante == "encerrado":
            return {}
        config = self._gz_empresa()._gz_adesao_mensagem(momento)
        # FW1: no modo restrito do WhatsApp a mensagem automática não sai — a tela não a promete.
        restrito = modo_restrito(self.env)
        no_whatsapp = (config["texto_whatsapp"] or "") if config["ativo"] and not restrito else ""
        if "{pedido}" in no_whatsapp:
            numero = self.env._("Guarde este número. Ele também está na mensagem do WhatsApp.")
        else:
            numero = self.env._("Guarde este número.")
        frases = {
            "numero": numero,
            "acompanhar": self.env._("Por ali você inclui, corrige ou remove dependentes até a "
                                     "conferência."),
        }
        if termo and "{link_pedido}" in no_whatsapp:
            if final:
                onde = self.env._("O link está no seu WhatsApp (celular terminado em ••••-%s)",
                                  final)
            else:
                onde = self.env._("O link está no seu WhatsApp")
            if validade:
                frases["assinar_depois"] = self.env._(
                    "Prefere assinar depois? %(o)s e vale até %(v)s.", o=onde, v=validade)
            else:
                frases["assinar_depois"] = self.env._("Prefere assinar depois? %s.", onde)
        elif termo:
            frases["assinar_depois"] = self.env._(
                "Se fechar esta página, volte aqui com o seu CPF: com o código no celular, você "
                "assina por lá.")
        elif alerta == "recusado":
            frases["termo_problema"] = self.env._(
                "O termo foi recusado e, sem a assinatura, o pedido não segue. Foi engano? Peça "
                "um termo novo pelo link do seu pedido ou fale com a recepção.")
        elif alerta == "vencido":
            frases["termo_problema"] = self.env._(
                "O prazo para assinar o termo terminou. Peça um termo novo pelo link do seu "
                "pedido ou fale com a recepção.")
        elif falta_assinar and restrito:
            frases["assinar_preparando"] = self.env._(
                "O termo está sendo preparado. Em alguns minutos, volte aqui com o seu CPF: com o "
                "código no celular, você assina por lá. Dúvidas? Fale com a recepção.")
        elif falta_assinar:
            frases["assinar_preparando"] = self.env._(
                "O termo está sendo preparado e chega pelo seu WhatsApp. Se não chegar em alguns "
                "minutos, fale com a recepção.")
        if faltam:
            frases["faltam"] = self.env._("Para aprovar, precisamos de: %s.", _juntar(faltam))
            # FN1 (2110b): o MESMO alerta da tela das fotos (a liberação para agendar depende
            # deles; agora, pelo link do WhatsApp ou na recepção), sem prazo.
            frases["faltam_aviso"] = self._gz_docs_alerta()
        return frases

    def _gz_tela_indicacao(self):
        """O link do WhatsApp para indicar o convênio (o código de indicação do titular, se já
        existir; a tela não cria nada)."""
        self.ensure_one()
        registro = self.sudo()
        codigo = registro.titular_id.gz_referral_codigo
        if not codigo:
            return False
        base = self.env["ir.config_parameter"].sudo().get_param("web.base.url", "").rstrip("/")
        convenio = registro.titular_vinculo_id.convenio_id or registro.convenio_id
        # FN4 (2110b): "no convênio Coopera" — ou "no Convênio Coopera", nunca "convênio Convênio"
        nome = com_convenio(convenio._gz_adesao_nome_publico() if convenio else "")
        link = "%s/indique/%s" % (base, codigo)
        if registro.tipo == "cadastro":
            texto = self.env._("Fiz meu cadastro no %(c)s pela Convsul, direto na conta "
                               "de luz. Veja: %(l)s", c=nome, l=link)
        else:
            texto = self.env._("Incluí minha família no %(c)s pela Convsul, direto na "
                               "conta de luz. Veja: %(l)s", c=nome, l=link)
        return "https://wa.me/?text=%s" % quote(texto)

    def _gz_tela_recusa(self):
        """A tela do gz_sign quando o titular RECUSA o termo do convênio: o pedido não segue, e
        o que fazer se foi engano — com a recepção desta unidade. Sem passos nem botões."""
        self.ensure_one()
        tela = self._gz_tela_montar(com_documentos=False)
        numero = tela["recepcao"]["numero"]
        valores = {"t": tela["tipo_pedido"], "p": tela["numero"]}
        if numero:
            texto = self.env._("O seu %(t)s nº %(p)s não segue sem a assinatura. Foi engano? Peça "
                               "um termo novo pelo link do seu pedido ou fale com a recepção: "
                               "%(n)s.", n=numero, **valores)
        else:
            texto = self.env._("O seu %(t)s nº %(p)s não segue sem a assinatura. Foi engano? Peça "
                               "um termo novo pelo link do seu pedido ou fale com a recepção da "
                               "%(u)s.", u=tela["recepcao"]["nome"], **valores)
        tela.update(titulo=self.env._("Recusa registrada"), texto=texto, passos=[], faltam=[],
                    assinar=False, indicacao=False, frases={})
        return tela
