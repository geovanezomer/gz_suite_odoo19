# -*- coding: utf-8 -*-
"""
Rotas públicas da emissão rápida.

``auth="public"`` significa que não há login — o controle de acesso é o
token na URL. Cada rota valida o token antes de qualquer coisa; sem ele
válido, devolve 404 em vez de erro de permissão, para não confirmar a
quem sonda que a rota existe.
"""
import logging
import uuid

from datetime import datetime, time, timedelta

from werkzeug.urls import url_quote

from odoo import _, fields, http
from odoo.exceptions import UserError
from odoo.http import content_disposition, request

from ..models.gz_documento import gz_documento_valido
from ..models.gz_valor_extenso import reais

_logger = logging.getLogger(__name__)


class EmissaoRapida(http.Controller):

    def _link(self, token):
        """Localiza o link ativo, ou None."""
        if not token:
            return None
        return request.env["gz.emissao.link"].sudo().search([
            ("token", "=", token), ("active", "=", True),
        ], limit=1) or None

    # ------------------------------------------------------------------
    @http.route("/emitir/<string:token>", type="http", auth="public",
                website=False, csrf=True)
    def formulario(self, token, **kwargs):
        link = self._link(token)
        if not link:
            # 404 em vez de 403: negar acesso confirmaria que a rota
            # existe e convidaria a tentar outros tokens.
            return request.not_found()

        company = link.company_id
        registro = None
        if kwargs.get("r"):
            candidato = request.env["gz.emissao.registro"].sudo().browse(
                int(kwargs["r"]) if str(kwargs["r"]).isdigit() else 0)
            # Confere o vínculo: sem isso, trocar o número na URL exibiria
            # atendimento de outro operador.
            if candidato.exists() and candidato.link_id == link:
                registro = candidato

        return request.render("gz_emissao_rapida.formulario", {
            "link": link,
            "company": company,
            "formas": company.gz_emissao_formas_disponiveis(),
            "whatsapp": company.gz_emissao_whatsapp_ativo,
            "erro": kwargs.get("erro"),
            "registro": registro,
            "chave_envio": self._nova_chave(),
            "reais": reais,
            # Enquanto não há resultado, o painel da direita fica vazio.
            # As últimas emissões ocupam esse espaço — e resolvem o
            # pedido mais comum do balcão, que é reimprimir o que
            # acabou de sair.
            "ultimas": (request.env["gz.emissao.registro"].sudo().search(
                [("link_id", "=", link.id)], order="id desc", limit=10)
                if not registro else None),
        })

    # ------------------------------------------------------------------
    @http.route("/emitir/<string:token>/buscar", type="jsonrpc", auth="public",
                methods=["POST"], csrf=False)
    def buscar_parceiro(self, token, documento=None, **kwargs):
        """Devolve os dados de um parceiro pelo CPF/CNPJ.

        Chamada enquanto o operador digita, para que o cadastro existente
        seja reaproveitado sem que ele precise redigitar tudo. Sem isso, a
        busca só aconteceria na hora de emitir — tarde demais para poupar
        trabalho.

        Devolve apenas o necessário para preencher o formulário. Expor mais
        transformaria a rota numa consulta à base de clientes.
        """
        link = self._link(token)
        if not link:
            return {}

        documento = "".join(c for c in (documento or "") if c.isdigit())
        if len(documento) not in (11, 14):
            return {}

        # A validação viaja junto com a busca, na mesma chamada que já
        # acontece a cada CPF digitado. Uma rota separada só para isto
        # dobraria as requisições do balcão sem ganho nenhum.
        if not gz_documento_valido(documento):
            return {
                "encontrado": False,
                "valido": False,
                "tipo": "CNPJ" if len(documento) == 14 else "CPF",
            }

        # Comparação no banco, não em Python.
        #
        # A versão anterior carregava até 5.000 parceiros e comparava um a
        # um. Três problemas de uma vez: acima do limite o cliente existente
        # não era encontrado e virava cadastro duplicado — silenciosamente,
        # pelo código que existe para evitar duplicidade; cada tecla digitada
        # lia 5.000 registros; e o custo crescia com a base.
        #
        # regexp_replace resolve a formatação (o l10n_br grava
        # 123.456.789-09, o operador digita só números) e o índice funcional
        # criado em init() abaixo mantém a busca em tempo constante. É a
        # mesma técnica que o gz_clinica usa no totem de auto check-in.
        request.env.cr.execute(
            """
            SELECT id FROM res_partner
             WHERE vat IS NOT NULL
               AND regexp_replace(vat, '\\D', '', 'g') = %s
             ORDER BY id
             LIMIT 1
            """,
            (documento,),
        )
        linha = request.env.cr.fetchone()
        if not linha:
            # Não cadastrado. Se o documento é um CNPJ e o gz_addons está
            # instalado, tenta a Receita — o operador não precisa cadastrar
            # no meio do atendimento, com o cliente esperando de pé.
            #
            # NÃO grava nada aqui: devolve os dados para o formulário. Criar
            # parceiro a partir de rota pública deixaria qualquer um com o
            # link semeando cadastro na base.
            sugerido = self._gz_sugerir_da_receita(documento)
            if sugerido:
                return sugerido
            return {"encontrado": False, "valido": True}

        p = request.env["res.partner"].sudo().browse(linha[0])
        return {
            "encontrado": True,
            "valido": True,
            "nome": p.name or "",
            "email": p.email or "",
            # Só `phone`: o Odoo 19 removeu `mobile` de res.partner, e a
            # referência levantava AttributeError — erro 500 sempre que a
            # busca ENCONTRAVA alguém. Quem não estava cadastrado recebia
            # o formulário em branco e seguia; quem estava, travava.
            #
            # O gz_clinica_recepcao já documentava isso em api.py; a
            # correção não tinha chegado aqui.
            "telefone": p.phone or "",
            "cidade": p.city or "",
            "cep": p.zip or "",
        }

    def _gz_sugerir_da_receita(self, documento):
        """Dados da Receita para preencher o formulário, sem gravar nada.

        Só para CNPJ: CPF não tem base pública com estes dados.

        A consulta é opcional por desenho — o módulo funciona sem o
        gz_addons, e falha de rede não pode travar o atendimento. Em
        qualquer problema devolve vazio e o operador digita, como faz hoje.
        """
        if len(documento) != 14:
            return {}
        try:
            from odoo.addons.gz_addons.models.gz_cnpj_api import (
                consultar, normalizar,
            )
        except ImportError:
            return {}

        try:
            dados = normalizar(consultar(documento, timeout=8))
        except Exception as exc:  # noqa: BLE001
            _logger.info(
                "Emissão rápida: consulta de CNPJ %s não concluída (%s)",
                documento, str(exc)[:150])
            return {}
        if not dados:
            return {}

        cadastro = dados["cadastro"]
        return {
            "encontrado": False,
            "sugerido_da_receita": True,
            "nome": cadastro.get("name") or "",
            "email": cadastro.get("email") or "",
            "telefone": cadastro.get("phone") or "",
            "cidade": cadastro.get("city") or "",
            "cep": cadastro.get("zip") or "",
            # Situação irregular aparece ANTES de emitir, não depois da
            # rejeição da prefeitura.
            "aviso": (dados["avisos"][0] if dados["avisos"] else ""),
        }

    @http.route("/emitir/<string:token>/enviar", type="http", auth="public",
                methods=["POST"], website=False, csrf=True)
    def enviar(self, token, **post):
        link = self._link(token)
        if not link:
            return request.not_found()

        def recusar(mensagem):
            """Devolve o formulário preenchido com o motivo da recusa.

            Preservar o que foi digitado importa: no balcão, perder os
            dados por causa de um valor errado significa refazer tudo com
            o cliente esperando.
            """
            return request.render("gz_emissao_rapida.formulario", {
                "link": link,
                "company": link.company_id,
                "formas": link.company_id.gz_emissao_formas_disponiveis(),
                "whatsapp": link.company_id.gz_emissao_whatsapp_ativo,
                "erro": mensagem,
                "dados": post,
                # chave NOVA: o formulário devolvido é um envio novo (o recusado não lançou nada)
                "chave_envio": self._nova_chave(),
                "reais": reais,
            })

        # A3: valor que não ficou claro ("1.500") volta perguntando — no total E nas linhas da
        # divisão (lá, um valor ilegível era ignorado em silêncio e a primeira forma levava tudo)
        for campo in self.CAMPOS_VALOR:
            erro = self._ler_valor(post.get(campo))[1]
            if erro:
                return recusar(erro)
        valor = self._valor_do_post(post.get("valor"))
        if valor <= 0:
            return recusar("Informe um valor maior que zero.")

        # Teto por empresa. A tela é acessada sem login, por link
        # compartilhado — limitar o valor reduz o estrago de um erro de
        # digitação ou de um link que vazou. A validação é no servidor
        # porque qualquer checagem no navegador é contornável.
        excedeu = link.company_id.gz_emissao_validar_valor(valor)
        if excedeu:
            return recusar(excedeu)

        dados = {
            "documento": post.get("documento"),
            "nome": post.get("nome"),
            "email": post.get("email"),
            "telefone": post.get("telefone"),
            "cidade": post.get("cidade"),
            "cep": post.get("cep"),
            "descricao": post.get("descricao"),
            "valor": valor,
            "forma": post.get("forma") or "dinheiro",
            "formas": self._formas_do_post(post),
            "tipo": post.get("tipo") or "nota",
            "motivo": post.get("motivo"),
            # FIN-6: a chave do envio — o segundo POST com ela devolve o mesmo atendimento
            "chave": post.get("chave"),
        }

        Registro = request.env["gz.emissao.registro"].sudo()
        try:
            registro = Registro.gz_processar(link, dados)
        except UserError as exc:
            # UserError é mensagem escrita para o operador ler — teto de
            # valor, forma de pagamento sem diário, dado obrigatório
            # faltando. Vai para a tela como está.
            return recusar(str(exc))
        except Exception:  # noqa: BLE001
            # Qualquer outra coisa é falha interna, e o texto dela não foi
            # escrito para leigo nenhum: traz nome de modelo, campo, às
            # vezes SQL. Esta página é pública e sem login.
            #
            # O operador recebe um código; o log recebe o mesmo código com
            # o traceback inteiro. Quem atende o chamado cruza os dois em
            # um grep, sem que a página tenha publicado o interior do
            # sistema para quem passar por ali.
            ocorrencia = uuid.uuid4().hex[:8].upper()
            _logger.exception(
                "Emissão rápida: falha ao processar [ocorrência %s] "
                "link=%s empresa=%s valor=%s",
                ocorrencia, link.id, link.company_id.id, valor)
            return recusar(_(
                "Não foi possível concluir a emissão. O atendimento pode "
                "continuar: o pagamento não foi registrado e nada foi "
                "gravado.\n\n"
                "Informe o código %s ao suporte."
            ) % ocorrencia)

        # Volta ao formulário com o resultado ao lado, em vez de trocar de
        # página: o operador emite várias notas seguidas, e recarregar o
        # formulário do zero a cada uma custa tempo no balcão.
        return request.redirect("/emitir/%s?r=%s" % (token, registro.id))

    @staticmethod
    def _nova_chave():
        """FIN-6 / UIX-02: uma chave por formulário aberto (campo oculto `chave`). O servidor
        devolve o mesmo atendimento para a mesma chave — o duplo toque não cobra duas vezes."""
        return uuid.uuid4().hex

    #: os campos de valor que a tela manda (o total e as linhas da divisão)
    CAMPOS_VALOR = ("valor", "valor_2", "valor_3")

    @staticmethod
    def _ler_valor(bruto):
        """O valor em reais do jeito que o balcão digita: `(valor, erro)`.

        A MESMA regra do JS (`gzEmissaoReais.centavos`, em `emissao.js`) — a tela e o servidor
        não podem ler o mesmo texto de dois jeitos (A3, levantamento de 11/11/2026: "1.500" era
        R$ 1.500,00 no aviso de teto da tela e R$ 1,50 aqui, na nota).

        * com vírgula: formato brasileiro — os pontos são de milhar ("1.500,00"); no máximo 2
          casas depois da vírgula;
        * sem vírgula e com mais de um ponto: pontos de milhar ("1.500.000");
        * sem vírgula e com UM ponto seguido de 3 algarismos ("1.500"): AMBÍGUO — é mil e
          quinhentos ou um e cinquenta? Recusado com a pergunta, nunca adivinhado;
        * sem vírgula e com um ponto e 1–2 casas ("10.50", do teclado numérico): decimal.
        """
        texto = "".join(c for c in (bruto or "") if c.isdigit() or c in ",.-")
        if not texto:
            return 0.0, ""
        exemplo = (bruto or "").strip()
        if "," in texto:
            inteiro, _virgula, casas = texto.rpartition(",")
            if "," in inteiro or len(casas) > 2:
                return 0.0, ("O valor \"%s\" não ficou claro. Escreva os centavos depois da "
                              "vírgula, com até 2 casas (ex.: 1.500,00 ou 1,50).") % exemplo
            texto = inteiro.replace(".", "") + "." + casas
        elif texto.count(".") > 1:
            texto = texto.replace(".", "")
        elif "." in texto and len(texto.rpartition(".")[2]) == 3:
            return 0.0, ("O valor \"%(v)s\" é R$ %(v)s,00 ou R$ %(c)s? Escreva os centavos depois "
                         "da vírgula (ex.: %(v)s,00).") % {
                "v": texto, "c": texto.replace(".", ",")[:-1]}
        try:
            return float(texto), ""
        except ValueError:
            return 0.0, ("O valor \"%s\" não é um número.") % exemplo

    @classmethod
    def _valor_do_post(cls, bruto):
        """O valor lido (`_ler_valor`); o que não ficou claro vale 0 — nunca um palpite.

        UMA função, usada tanto pelo total quanto pelas linhas da divisão. Duas conversões
        parecidas em lugares diferentes divergem — e a divergência seria silenciosa: a soma das
        formas nunca fecharia com o total. Quem precisa dizer o PORQUÊ ao operador usa
        `_ler_valor` (o `enviar` confere os três campos antes de tudo)."""
        return cls._ler_valor(bruto)[0]

    def _formas_do_post(self, post):
        """Lê as formas de pagamento enviadas pela tela.

        A tela manda `forma` e `valor` para o caso simples e, quando o
        operador divide, acrescenta `forma_2`/`valor_2` e
        `forma_3`/`valor_3`. Três é o teto de propósito: acima disso a
        conferência da gaveta no fim do turno vira quebra-cabeça, e
        divisão em quatro formas não é atendimento de recepção, é
        negociação — que pertence ao financeiro.

        Linha sem valor é ignorada em silêncio: o operador que abre o
        campo de divisão e desiste não deve ser punido com erro.
        """
        total = self._valor_do_post(post.get("valor"))

        # As linhas extras trazem valor proprio; a PRIMEIRA leva o resto.
        # E como a recepcao pensa e fala: "vinte no cartao, o resto em
        # dinheiro". Obrigar o operador a digitar tambem o valor da
        # primeira seria pedir que ele faca a subtracao de cabeca com o
        # cliente esperando — e errar ali gera fatura meio paga.
        extras = []
        for sufixo in ("_2", "_3"):
            valor = self._valor_do_post(post.get("valor%s" % sufixo))
            forma = post.get("forma%s" % sufixo)
            if valor <= 0 or not forma:
                continue
            extras.append({"forma": forma, "valor": valor})

        if not extras:
            return [{"forma": post.get("forma") or "dinheiro",
                     "valor": total}]

        # Centavos inteiros, mesmo motivo do JS: somar 0.1 + 0.2 em ponto
        # flutuante da 0.30000000000000004, e a conferencia contra o total
        # acusaria diferenca inexistente.
        soma_extras = sum(round(e["valor"] * 100) for e in extras)
        resto = round(total * 100) - soma_extras
        formas = []
        if resto > 0:
            formas.append({"forma": post.get("forma") or "dinheiro",
                           "valor": resto / 100.0})
        formas.extend(extras)
        return formas

    @http.route("/emitir/<string:token>/status/<int:registro_id>",
                type="jsonrpc", auth="public", methods=["POST"], csrf=False)
    def status(self, token, registro_id, **kwargs):
        """Situação atual da nota, para a tela acompanhar sem recarregar.

        A administração leva alguns segundos e às vezes minutos. Em vez de
        deixar o operador olhando tela parada com o cliente na frente, a
        página consulta periodicamente e mostra os botões de download
        quando os arquivos existirem.
        """
        link = self._link(token)
        if not link:
            return {}
        registro = request.env["gz.emissao.registro"].sudo().browse(registro_id)
        if not registro.exists() or registro.link_id != link:
            return {}

        move = registro.move_id
        # Uma consulta à administração a cada verificação seria abusiva;
        # o cron do módulo de emissão já faz isso. Aqui só lemos o estado.
        return {
            "situacao": registro.situacao,
            "fiscal_state": move.l10n_br_fiscal_state if move else False,
            "numero": move.l10n_br_fiscal_number if move else "",
            "codigo": move.l10n_br_fiscal_verification_code if move else "",
            "url_publica": move.l10n_br_fiscal_url if move else "",
            "tem_pdf": bool(move.l10n_br_fiscal_pdf_id) if move else False,
            "tem_xml": bool(move.l10n_br_fiscal_xml_id) if move else False,
            "mensagem": registro.mensagem_erro or "",
        }

    # ==================================================================
    # Recibo / comprovante
    #
    # Documento próprio, e não a tela impressa. A versão anterior
    # chamava window.print() sobre a página de atendimento e o CSS de
    # impressão escondia o cabeçalho — saía uma tabela solta no alto de
    # uma folha A4, sem logo, sem razão social, sem CNPJ e sem
    # assinatura. Cumpria o papel de informar; não o de comprovar.
    # ==================================================================
    def _registro_do_link(self, token, registro_id):
        """Registro pertencente ao link, ou (None, None).

        A conferência de vínculo é o que impede trocar o número na URL e
        ler o atendimento de outro operador — e, aqui, o nome e o CPF do
        cliente dele.
        """
        link = self._link(token)
        if not link:
            return None, None
        registro = request.env["gz.emissao.registro"].sudo().browse(registro_id)
        if not registro.exists() or registro.link_id != link:
            return None, None
        return link, registro

    @http.route("/emitir/<string:token>/recibo/<int:registro_id>",
                type="http", auth="public", website=False)
    def recibo(self, token, registro_id, **kwargs):
        """Recibo em página web, pronto para imprimir do navegador."""
        link, registro = self._registro_do_link(token, registro_id)
        if not registro:
            return request.not_found()

        return request.render("gz_emissao_rapida.recibo_pagina", {
            "rec_dados": registro.gz_recibo_dados(),
            "token": token,
            "imprimir": kwargs.get("imprimir") in ("1", "true", "sim"),
        })

    @http.route("/emitir/<string:token>/recibo/<int:registro_id>/pdf",
                type="http", auth="public", website=False)
    def recibo_pdf(self, token, registro_id, **kwargs):
        """O mesmo recibo em PDF, para arquivar ou anexar a um e-mail.

        Se o wkhtmltopdf não estiver disponível ou falhar, devolve a
        versão em página em vez de erro. O balcão tem um cliente de pé
        esperando o comprovante — degradar para HTML é ruim; não
        entregar nada é pior.
        """
        link, registro = self._registro_do_link(token, registro_id)
        if not registro:
            return request.not_found()

        try:
            conteudo, _formato = request.env["ir.actions.report"].sudo(
            )._render_qweb_pdf(
                "gz_emissao_rapida.action_report_recibo", [registro.id])
        except Exception:  # noqa: BLE001
            _logger.warning(
                "Emissão rápida: PDF do recibo %s não gerado; "
                "devolvendo a versão em página.", registro.id, exc_info=True)
            return request.redirect(
                "/emitir/%s/recibo/%s" % (token, registro.id))

        nome = "Recibo-%s.pdf" % (
            (registro.numero_documento or str(registro.id)).replace("/", "-"))
        return request.make_response(conteudo, headers=[
            ("Content-Type", "application/pdf"),
            ("Content-Length", len(conteudo)),
            ("Content-Disposition", content_disposition(nome)),
        ])

    # ==================================================================
    # O dia do operador: segunda via, cancelamento, fechamento
    # ==================================================================
    def _registros_do_dia(self, link):
        """Atendimentos deste canal, hoje, no fuso da empresa.

        Fuso da empresa e nao UTC: as 21h de Forquilhinha ainda sao
        "hoje", mas em UTC ja viraram o dia seguinte — e o operador do
        turno da noite veria a lista zerar no meio do expediente.
        """
        Registro = request.env["gz.emissao.registro"].sudo()
        agora = fields.Datetime.now()
        referencia = Registro.new({"company_id": link.company_id.id})
        try:
            hoje = referencia._gz_para_fuso(agora).date()
        except Exception:  # noqa: BLE001
            hoje = fields.Date.today()

        inicio = fields.Datetime.to_string(
            datetime.combine(hoje, time.min) - timedelta(hours=12))
        candidatos = Registro.search(
            [("link_id", "=", link.id), ("create_date", ">=", inicio)],
            order="id desc")
        return candidatos.filtered(
            lambda r: r.create_date
            and r._gz_para_fuso(r.create_date).date() == hoje)

    @http.route("/emitir/<string:token>/dia", type="http", auth="public",
                website=False)
    def dia(self, token, **kwargs):
        """Atendimentos de hoje, com segunda via e cancelamento.

        Existe porque o paciente volta. Perdeu o recibo, quer a nota de
        novo, ou o operador precisa conferir se aquele atendimento saiu.
        Sem esta tela, cada um desses vira telefonema.
        """
        link = self._link(token)
        if not link:
            return request.not_found()

        registros = self._registros_do_dia(link)
        return request.render("gz_emissao_rapida.pagina_dia", {
            "link": link,
            "company": link.company_id,
            "token": token,
            "registros": registros,
            "resumo": self._resumo_do_dia(registros),
            "aviso": kwargs.get("aviso") or "",
            "reais": reais,
        })

    def _resumo_do_dia(self, registros):
        """Quanto entrou, por forma, no que nao foi cancelado.

        E o numero que a recepcao confere contra a gaveta no fim do
        turno. Cancelado fica de fora do total, mas aparece na lista —
        somar o que foi desfeito seria mentir; esconder impediria de
        entender a diferenca.
        """
        validos = registros.filtered(lambda r: not r.cancelado)
        rotulos = dict(
            request.env["gz.emissao.registro"]._fields[
                "forma_pagamento"].selection)

        por_forma = {}
        for registro in validos:
            linhas = registro.pagamento_ids or []
            if linhas:
                for linha in linhas:
                    por_forma.setdefault(linha.forma, 0.0)
                    por_forma[linha.forma] += linha.valor
            elif registro.forma_pagamento:
                por_forma.setdefault(registro.forma_pagamento, 0.0)
                por_forma[registro.forma_pagamento] += registro.valor

        return {
            "atendimentos": len(validos),
            "cancelados": len(registros) - len(validos),
            "total": sum(por_forma.values()),
            "formas": [
                {"rotulo": rotulos.get(chave, chave), "valor": valor}
                for chave, valor in sorted(por_forma.items())
            ],
        }

    @http.route("/emitir/<string:token>/cancelar/<int:registro_id>",
                type="http", auth="public", methods=["POST"], csrf=True)
    def cancelar(self, token, registro_id, **post):
        """Cancela um atendimento do proprio canal, do proprio dia."""
        link, registro = self._registro_do_link(token, registro_id)
        if not registro:
            return request.not_found()

        try:
            fiscal = registro.gz_cancelar(post.get("motivo"), link=link)
            if fiscal:
                aviso = (
                    "Atendimento cancelado no financeiro. ATENÇÃO: a "
                    "nota fiscal %s continua VÁLIDA na prefeitura. "
                    "Avise o departamento financeiro para solicitar o "
                    "cancelamento dela — há prazo." % registro.numero_documento)
            else:
                aviso = "Atendimento cancelado."
        except UserError as exc:
            aviso = str(exc)
        except Exception:  # noqa: BLE001
            _logger.exception("Emissão rápida: cancelamento falhou")
            aviso = ("Não foi possível cancelar. Avise o financeiro antes "
                     "de tentar de novo.")

        return request.redirect("/emitir/%s/dia?aviso=%s"
                                % (token, url_quote(aviso)))

    @http.route("/emitir/<string:token>/baixar/<int:registro_id>/<string:tipo>",
                type="http", auth="public")
    def baixar(self, token, registro_id, tipo, **kwargs):
        """Entrega o XML ou o PDF da nota ao operador."""
        link = self._link(token)
        if not link:
            return request.not_found()
        registro = request.env["gz.emissao.registro"].sudo().browse(registro_id)
        if not registro.exists() or registro.link_id != link:
            return request.not_found()

        move = registro.move_id
        anexo = (move.l10n_br_fiscal_pdf_id if tipo == "pdf"
                 else move.l10n_br_fiscal_xml_id) if move else False
        if not anexo:
            return request.not_found()

        # Servimos os bytes daqui, e não com um redirect para /web/content.
        #
        # Aquela rota aplica as ACLs normais, e quem chega nesta tela é o
        # usuário Público — que não lê account.move nem seus anexos. O
        # redirect devolvia erro de acesso, e a conferência de token e de
        # vínculo feita acima nunca era exercitada. Era funcionalidade
        # quebrada, não frágil.
        #
        # A alternativa seria marcar os anexos como public=True, e é a
        # saída errada: entregaria o documento fiscal a quem adivinhasse
        # um id, descartando justamente a proteção por token que este
        # módulo construiu. Aqui o token continua sendo o portão.
        conteudo = anexo.sudo().raw
        if not conteudo:
            return request.not_found()
        return request.make_response(conteudo, headers=[
            ("Content-Type", anexo.sudo().mimetype or "application/octet-stream"),
            ("Content-Length", len(conteudo)),
            ("Content-Disposition", content_disposition(anexo.sudo().name)),
        ])
