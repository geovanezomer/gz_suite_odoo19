# -*- coding: utf-8 -*-
"""Obra 0811 · REL, item 4 (ENG-REL §3.5): o endereço pelo CEP, buscado pelo SERVIDOR (o navegador
não fala mais com o ViaCEP: a CSP da página volta a `connect-src 'self'` — a troca no JS é do L4).

Só o CEP sai da máquina (8 dígitos, numa URL fixa); nada do associado. A resposta é cortada e limpa
(sem invisíveis, tamanhos fixos, UF de 2 letras); qualquer falha vira a frase "preencha à mão" — o
formulário nunca depende da busca."""
import json
import logging
import re
import time

import requests

from odoo import api, models

from odoo.addons.gz_clinica_adesao.models.higiene import sem_invisiveis

_logger = logging.getLogger(__name__)

URL_VIACEP = "https://viacep.com.br/ws/%s/json/"
#: (conexão, leitura) em segundos — a pessoa está no balcão esperando
PRAZO = (2, 2)
#: o prazo TOTAL da leitura (com `stream=True`, o de leitura acima vale por pedaço)
PRAZO_TOTAL = 4
CORPO_MAXIMO = 4096
CEP = re.compile(r"[0-9]{8}")
UF = re.compile(r"[A-Z]{2}")
CORTES = {"rua": 120, "bairro": 80, "cidade": 80}
ERRO_CEP = "Digite os 8 números do CEP."
ERRO_NAO_ACHOU = "Não achamos este CEP; preencha o endereço à mão."
ERRO_REDE = "A busca de CEP não respondeu; preencha o endereço à mão."
ERRO_TETO = "Muitas buscas de CEP nesta hora; preencha o endereço à mão."


def limpar_cep(valor):
    """Os 8 dígitos do CEP, ou "" (tira ".", "-" e espaço; mais de 12 caracteres não é CEP)."""
    if not isinstance(valor, str) or len(valor) > 12:
        return ""
    numero = re.sub(r"[.\- ]", "", valor)
    return numero if CEP.fullmatch(numero) else ""


def _campo(valor, limite):
    texto = sem_invisiveis(valor if isinstance(valor, str) else "")
    return " ".join(texto.split())[:limite]


class GzRecepcaoCep(models.AbstractModel):
    _name = "gz.recepcao.cep"
    _description = "Gestão de Contratos: endereço pelo CEP (no servidor)"

    @api.model
    def _gz_buscar(self, cep):
        """{"ok", "rua", "bairro", "cidade", "uf", "erro"} — nunca levanta."""
        vazio = {"ok": False, "rua": "", "bairro": "", "cidade": "", "uf": "", "erro": ""}
        numero = limpar_cep(cep)
        if not numero:
            return dict(vazio, erro=ERRO_CEP)
        dados = self._gz_viacep(numero)
        if dados is None:
            return dict(vazio, erro=ERRO_REDE)
        if dados.get("erro"):
            return dict(vazio, erro=ERRO_NAO_ACHOU)
        uf = dados.get("uf") if isinstance(dados.get("uf"), str) else ""
        return {"ok": True, "rua": _campo(dados.get("logradouro"), CORTES["rua"]),
                "bairro": _campo(dados.get("bairro"), CORTES["bairro"]),
                "cidade": _campo(dados.get("localidade"), CORTES["cidade"]),
                "uf": uf if UF.fullmatch(uf) else "", "erro": ""}

    @api.model
    def _gz_viacep(self, numero):
        """O objeto JSON do ViaCEP para `numero` (8 dígitos), ou None quando a busca não respondeu
        direito (rede, prazo, status ≠ 200, redirecionamento, corpo grande, que não é JSON ou não é
        objeto). O registro do
        servidor guarda só a classe do erro (nada do CEP)."""
        try:
            resposta = requests.get(URL_VIACEP % numero, timeout=PRAZO, allow_redirects=False,
                                    headers={"Accept": "application/json"}, stream=True)
        except requests.RequestException as erro:
            _logger.info("Gestão de Contratos: a busca de CEP falhou (%s)", type(erro).__name__)
            return None
        with resposta:
            if resposta.status_code != 200:
                _logger.info("Gestão de Contratos: a busca de CEP voltou %s", resposta.status_code)
                return None
            corpo = b""
            limite = time.monotonic() + PRAZO_TOTAL
            try:
                for pedaco in resposta.iter_content(1024):
                    corpo += pedaco
                    if len(corpo) > CORPO_MAXIMO or time.monotonic() > limite:
                        return None
            except requests.RequestException as erro:
                _logger.info("Gestão de Contratos: a busca de CEP falhou (%s)", type(erro).__name__)
                return None
        try:
            dados = json.loads(corpo.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            return None
        # o ViaCEP responde um objeto; outra coisa (lista, número) é resposta quebrada
        return dados if isinstance(dados, dict) else None
