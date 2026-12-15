# -*- coding: utf-8 -*-
# A cadeia dos controladores da área é LINEAR (cada um herda o anterior): login → área (R1) → atos
# (R2) → Contrato de Dependentes → relatório → correção (R3). Dois "irmãos" herdando a área duplicariam as rotas.
from . import login
from . import area
from . import acoes
from . import contrato
from . import relatorio
from . import correcao
# R4 (FR4): o pedido de desistência/cancelamento (na cadeia linear) e a página por token na
# transição (outra cadeia: herda o controlador do `gz_contratos_clinica`).
from . import r4
from . import transicao
# FR8 (24/10/2026): a aba Auditoria e a retenção do cancelamento (na cadeia linear, depois do R4).
from . import fr8
# FR13 (24/10/2026): a resposta à pergunta de segunda-feira (relatório à cooperativa).
from . import fr13
# FR14 (26/10/2026): exclusão de dependente ou cancelamento pela recepção (na cadeia linear).
from . import saida
# obra 0811 · REL (item 4): o CEP buscado pelo servidor (na ponta da cadeia linear, herda a FR14)
from . import cep
# obra 0811 · R-SEG parte 2: "Atualizar contato" e o "Desfazer" do número errado (na ponta da
# cadeia linear, herda o CEP)
from . import contato
# obra 0811 · L1b: a casca (menu em 4 grupos, topo, tema por cookie, /preferencias), na ponta da cadeia
from . import visual
# obra 0811 · L2: o Meu dia e as filas no visual novo (na ponta da cadeia linear, herda a casca)
from . import filas
from . import ficha_v
# obra 0811 · L4: o "Contrato de dependentes" (a busca do titular → Editar), na ponta da cadeia
from . import contratos_v
# obra 0811 · R-FAM: a ficha da família (na PONTA da cadeia linear, herda o controlador do L4)
from . import familia
# onda 4 (O4A): a porta única na ficha da família (folha nova; herda o controlador da ficha)
from . import porta_unica
# Onda 4 · O4B: "Voltar a ser associado", "Cancelar o contrato" a partir da ficha e o código da folha
# no anexar do papel (na PONTA da cadeia linear, herda a ficha da família)
from . import o4b
