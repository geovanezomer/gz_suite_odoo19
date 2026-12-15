# -*- coding: utf-8 -*-
"""Cliente da API do PontoWeb (Secullum).

O QUE FOI LIDO DO EXEMPLO OFICIAL
=================================
Autenticação em `https://autenticador.secullum.com.br/Token`, com
`grant_type=password` e o `client_id` do PontoWeb. Devolve
`access_token`.

Depois, `/ReinvidicacoesToken` traz as contas, e
`/ContasSecullumExterno/ListarBancos/` traz os bancos (empresas) que
aquele login enxerga. O id do banco escolhido vai no cabeçalho
`secullumidbancoselecionado` de toda chamada seguinte.

As batidas vêm de `FonteDados?DataInicio=...&DataFim=...`, e cada uma
traz `FuncionarioCpf`, `FuncionarioPis`, `Data`, `Hora`, `Tipo` e
`Origem`.

POR QUE O CPF É A CHAVE
=======================
`FuncionarioId` é o id interno do PontoWeb, que não existe aqui. CPF e
PIS existem nos dois lados — e já estão no cadastro do funcionário
(`gz_cpf` e `gz_pis`).

CPF primeiro porque é o que o RH sempre preenche; PIS como reserva.

CREDENCIAIS
===========
Em `ir.config_parameter`, não em campo de tela:
    gz_rh.pontoweb_usuario
    gz_rh.pontoweb_senha
    gz_rh.pontoweb_banco     (id do banco, por empresa: gz_rh.pontoweb_banco_<id>)

Senha em parâmetro de sistema não é ideal — o ideal seria um cofre —,
mas é o que o Odoo oferece sem infraestrutura nova, e fica fora da
tela de qualquer usuário comum.
"""
import json
import logging
import urllib.error
import urllib.parse
import urllib.request

from odoo import _, models
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)

AUTENTICADOR = "https://autenticador.secullum.com.br"
PONTOWEB = ("https://pontowebintegracaoexterna.secullum.com.br"
            "/IntegracaoExterna/")
CLIENT_ID = "3"
TIMEOUT = 60


class GzPontoWebClient(models.AbstractModel):
    _name = "gz.pontoweb.client"
    _description = "Cliente da API PontoWeb (Secullum)"

    # ------------------------------------------------------------------
    def _gz_param(self, chave, obrigatorio=True):
        valor = self.env["ir.config_parameter"].sudo().get_param(chave)
        if not valor and obrigatorio:
            raise UserError(_(
                "Falta a configuração '%(c)s'.\n\n"
                "Informe em Configurações → Técnico → Parâmetros do "
                "Sistema:\n"
                "· gz_rh.pontoweb_usuario\n"
                "· gz_rh.pontoweb_senha\n"
                "· gz_rh.pontoweb_banco (ou _banco_<id da empresa>)"
            ) % {"c": chave})
        return valor

    def _gz_http(self, url, metodo="GET", corpo=None, cabecalhos=None):
        """Uma chamada. Erro de rede vira mensagem em português.

        `urllib` e não `requests`: a suíte não declara requests como
        dependência, e acrescentar biblioteca externa para três
        chamadas HTTP é peso que não se paga.
        """
        dados = None
        cab = {"Content-Type": "application/json"}
        cab.update(cabecalhos or {})
        if corpo is not None:
            dados = json.dumps(corpo).encode("utf-8")
        req = urllib.request.Request(url, data=dados, headers=cab,
                                     method=metodo)
        try:
            with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
                return json.loads(r.read().decode("utf-8") or "null")
        except urllib.error.HTTPError as exc:
            detalhe = ""
            try:
                detalhe = exc.read().decode("utf-8")[:300]
            except Exception:  # noqa: BLE001
                pass
            raise UserError(_(
                "O PontoWeb recusou a chamada (HTTP %(c)s).\n\n%(d)s"
            ) % {"c": exc.code, "d": detalhe}) from exc
        except urllib.error.URLError as exc:
            raise UserError(_(
                "Não foi possível falar com o PontoWeb: %s\n\n"
                "Verifique a conexão do servidor com a internet."
            ) % exc.reason) from exc

    # ------------------------------------------------------------------
    def gz_autenticar(self):
        """Devolve o access_token.

        O endpoint de Token é `form-urlencoded`, não JSON — está assim
        no exemplo oficial, e mandar JSON devolve 400 sem explicar.
        """
        corpo = urllib.parse.urlencode({
            "grant_type": "password",
            "username": self._gz_param("gz_rh.pontoweb_usuario"),
            "password": self._gz_param("gz_rh.pontoweb_senha"),
            "client_id": CLIENT_ID,
        }).encode("utf-8")
        req = urllib.request.Request(
            AUTENTICADOR + "/Token", data=corpo,
            headers={"Content-Type": "application/x-www-form-urlencoded"},
            method="POST")
        try:
            with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
                resposta = json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            raise UserError(_(
                "O PontoWeb recusou o login (HTTP %s).\n\n"
                "Confira usuário e senha nos Parâmetros do Sistema."
            ) % exc.code) from exc
        except urllib.error.URLError as exc:
            raise UserError(_(
                "Sem conexão com o autenticador do PontoWeb: %s"
            ) % exc.reason) from exc

        token = resposta.get("access_token")
        if not token:
            raise UserError(_(
                "O PontoWeb não devolveu token. Resposta: %s"
            ) % str(resposta)[:200])
        return token

    def gz_listar_bancos(self, token):
        """As empresas que este login enxerga.

        Serve para descobrir o id que vai em `gz_rh.pontoweb_banco`.
        Sem ele, toda chamada seguinte é recusada.
        """
        return self._gz_http(
            AUTENTICADOR + "/ContasSecullumExterno/ListarBancos/",
            cabecalhos={"Authorization": "Bearer %s" % token}) or []

    def gz_listar_batidas(self, token, banco, data_inicio, data_fim,
                          cpf=None, pis=None):
        """As batidas do período, opcionalmente de um funcionário.

        `secullumidbancoselecionado` no cabeçalho é o que diz de QUAL
        empresa. Sem ele a API responde vazio sem erro — e alguém
        conclui que não houve batida.

        cpf/pis: quando informados, filtram na origem (campos
        FuncionarioCpf/FuncionarioPis do BatidaFiltro oficial). É o
        que o botão "Apurar o mês" usa: puxa só aquele funcionário,
        em vez de baixar o relógio inteiro.
        """
        params = {
            "DataInicio": data_inicio.strftime("%Y-%m-%d"),
            "DataFim": data_fim.strftime("%Y-%m-%d"),
        }
        if cpf:
            params["FuncionarioCpf"] = "".join(
                x for x in str(cpf) if x.isdigit())
        elif pis:
            params["FuncionarioPis"] = "".join(
                x for x in str(pis) if x.isdigit())
        query = urllib.parse.urlencode(params)
        return self._gz_http(
            PONTOWEB + "FonteDados?" + query,
            cabecalhos={
                "Authorization": "Bearer %s" % token,
                "secullumidbancoselecionado": str(banco),
            }) or []

    def gz_listar_afastamentos(self, token, banco, data_inicio, data_fim):
        """Afastamentos do período: férias, atestado, licença, suspensão.

        Endpoint `FuncionariosAfastamentos?dataInicio=&dataFim=`,
        conferido no exemplo oficial da Secullum
        (IntegracaoPontoWeb.cs → ListarAfastamentos).

        Por que importa para o banco de horas: sem afastamento, o dia
        de férias entra como FALTA — o dia inteiro vira saldo negativo
        e o banco de horas do funcionário fecha o mês devendo horas
        que ele não devia. Era o defeito mais caro desta importação.

        Campos que a API devolve: NumeroPis, Cpf, Inicio, Fim,
        DataInclusao, Motivo, JustificativaNome.
        """
        query = urllib.parse.urlencode({
            "dataInicio": data_inicio.strftime("%Y-%m-%d"),
            "dataFim": data_fim.strftime("%Y-%m-%d"),
        })
        return self._gz_http(
            PONTOWEB + "FuncionariosAfastamentos?" + query,
            cabecalhos={
                "Authorization": "Bearer %s" % token,
                "secullumidbancoselecionado": str(banco),
            }) or []

    def gz_testar_conexao(self):
        """Botão de teste — login e lista de bancos, sem importar nada."""
        token = self.gz_autenticar()
        bancos = self.gz_listar_bancos(token)
        linhas = "\n".join(
            "· %s — id %s" % (b.get("Nome") or b.get("nome") or "?",
                              b.get("Id") or b.get("id") or "?")
            for b in bancos[:20])
        raise UserError(_(
            "Conexão OK.\n\nBancos que este login enxerga:\n%(l)s\n\n"
            "Use o id em gz_rh.pontoweb_banco — ou, para separar por "
            "empresa, em gz_rh.pontoweb_banco_<id da empresa no Odoo>."
        ) % {"l": linhas or _("(nenhum)")})
