# -*- coding: utf-8 -*-
"""Leitura de extratos e anti-duplicidade, sem ORM.

PURO: este pacote não importa o Odoo (há teste estático). Quem grava
é ``services/importador.py``; aqui só se lê o arquivo e se classifica.

API pública:

* ``ofx.parse_ofx(conteudo) -> ExtratoArquivo``
* ``csv.parse_csv(conteudo, mapeamento=None) -> ExtratoArquivo``
* ``dedupe.classificar(transacoes, existentes, usar_historico=False) -> Classificacao``
* ``dedupe.sha256_arquivo(conteudo) -> str``

Os dois leitores devolvem o MESMO tipo (``ExtratoArquivo`` com
``Transacao``), para o importador não ter um caminho por formato. Valores
sempre em centavos inteiros: comparar float por igualdade é o convite a
``0.1 + 0.2 != 0.3`` que a anti-duplicidade não pode aceitar.
"""
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal


class ErroImportacao(ValueError):
    """Arquivo recusado. ``codigo`` estável para o chamador traduzir.

    A mensagem vem em inglês (regra da suíte: texto de código em inglês,
    pt_BR pelo .po). Este pacote não pode usar o ``_`` do Odoo, então o
    serviço traduz pelo ``codigo`` + ``params``.
    """

    def __init__(self, codigo, mensagem, **params):
        super().__init__(mensagem)
        self.codigo = codigo
        self.params = params


@dataclass(frozen=True)
class ErroLinha:
    """Problema numa linha do arquivo (CSV). ``linha`` é 1-based, como no editor."""
    linha: int
    codigo: str
    mensagem: str
    coluna: str = ''
    conteudo: str = ''

    def __str__(self):
        base = 'Line %s' % self.linha
        if self.coluna:
            base += ', column "%s"' % self.coluna
        return '%s: %s' % (base, self.mensagem)


@dataclass(frozen=True)
class Transacao:
    """Uma transação lida do arquivo.

    ``ordem`` é a posição no arquivo (0-based), estável mesmo depois da
    ordenação por data — é por ela que a prévia aponta "a 3ª transação".
    """
    ordem: int
    data: date
    centavos: int
    historico: str
    fitid: str = ''
    tipo: str = ''
    contraparte: str = ''
    memo: str = ''
    documento: str = ''
    linha: int = 0          # linha no arquivo (CSV); 0 no OFX

    @property
    def valor(self):
        return Decimal(self.centavos) / 100

    @property
    def natureza(self):
        return 'credito' if self.centavos >= 0 else 'debito'


@dataclass(frozen=True)
class ExtratoArquivo:
    formato: str                         # 'ofx' | 'csv'
    transacoes: tuple
    banco: str = ''
    agencia: str = ''
    conta: str = ''
    tipo_conta: str = ''
    moeda: str = 'BRL'
    data_inicio: date = None             # DTSTART, ou a 1ª transação
    data_fim: date = None                # DTEND, ou a última
    periodo_declarado: bool = False      # True se veio de DTSTART/DTEND
    saldo_final_centavos: int = None     # LEDGERBAL/BALAMT; None = arquivo não informa
    saldo_data: date = None              # LEDGERBAL/DTASOF
    saldo_disponivel_centavos: int = None  # AVAILBAL/BALAMT
    saldo_disponivel_data: date = None
    encoding: str = ''
    avisos: tuple = ()
    erros: tuple = field(default=())     # ErroLinha (CSV); OFX recusa em vez de pular
    mapeamento: dict = None              # CSV: mapeamento efetivo (para salvar no diário)

    @property
    def totais(self):
        creditos = sum(t.centavos for t in self.transacoes if t.centavos > 0)
        debitos = sum(t.centavos for t in self.transacoes if t.centavos < 0)
        return {
            'quantidade': len(self.transacoes),
            'creditos_centavos': creditos,
            'debitos_centavos': debitos,
            'liquido_centavos': creditos + debitos,
        }

    @property
    def saldo_inicial_calculado_centavos(self):
        """Saldo final − soma das transações, quando o arquivo traz o final.

        Só é o saldo de abertura do período se o DTASOF for o fim do
        período e o arquivo estiver completo — quem decide é o importador.
        """
        if self.saldo_final_centavos is None:
            return None
        return self.saldo_final_centavos - self.totais['liquido_centavos']
