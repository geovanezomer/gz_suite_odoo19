# -*- coding: utf-8 -*-
"""Papéis, guarda de ações e imutabilidade do prontuário.

Três problemas distintos que costumam ser tratados como um só, e é dessa
mistura que vem a complexidade.

## 1. Papéis são paralelos, não hierárquicos

A versão anterior fazia ``group_gestor`` implicar recepção, médico e
dentista. Consequência: o gestor **é** médico e **é** dentista. Toda
regra que dissesse "médico faz X" passaria a valer para ele, e a única
saída seria criar exceções — que é onde o modelo de permissão vira
labirinto.

Um dentista não é "um médico com permissões diferentes". São ofícios
distintos, e há quem seja os dois (buco-maxilo). A modelagem correta é
**cinco caixas independentes**, marcáveis em qualquer combinação.

O que É hierárquico é o *escopo* — próprios registros, clínica, rede.
Esse continua encadeado, porque é genuinamente cumulativo.

## 2. Esconder botão não é proteger

`action_iniciar_triagem` e as outras onze são métodos públicos:
**qualquer usuário autenticado chama por RPC**, com ou sem botão na
tela. E o `_gz_mudar_estado` validava a transição sem validar QUEM —
a recepção podia concluir triagem, o dentista podia finalizar consulta
médica.

A guarda fica no método, não na view. A view esconde para não poluir; o
método recusa porque é o que protege.

## 3. Prontuário finalizado é documento

Não havia bloqueio nenhum: consulta finalizada aceitava `write` normal.
Documento alterável depois não vale como prova — e prontuário é
exatamente isso.

**Nem o administrador edita.** Isso é decisão de produto, e das boas: é
o que dá integridade ao registro. Se um dia alguém "consertar" por
conveniência, o teste dedicado avisa.

O administrador destrava **reabrindo**, e a reabertura fica registrada
com a versão anterior preservada. Ele consegue corrigir sem apagar.
"""
import functools
import logging

from odoo import _, api, models
from odoo.exceptions import AccessError

_logger = logging.getLogger(__name__)

#: Papéis e o grupo de segurança correspondente.
PAPEIS = {
    "recepcao": "gz_clinica.group_recepcao",
    "enfermagem": "gz_clinica.group_enfermagem",
    "medico": "gz_clinica.group_medico",
    "dentista": "gz_clinica.group_dentista",
    "admin": "gz_clinica.group_gestor",
}

#: Rótulos para as mensagens de recusa. Dizer "você não tem permissão"
#: sem dizer de quem é a tarefa obriga o operador a perguntar.
ROTULOS = {
    "recepcao": "Recepção",
    "enfermagem": "Enfermagem",
    "medico": "Médico",
    "dentista": "Dentista",
    "admin": "Administrador",
}


def exige_papel(*papeis):
    """Recusa a ação a quem não tem nenhum dos papéis.

    Decorador em vez de verificação copiada nos doze métodos: a regra
    fica visível na assinatura de cada ação, e não há como esquecer de
    uma. Quem lê `@exige_papel("enfermagem")` acima de
    `action_iniciar_triagem` entende a regra sem procurar.

    Verifica ANTES de qualquer efeito — o estado não muda, a fila não é
    criada, o chatter não recebe mensagem.
    """
    def decorador(metodo):
        @functools.wraps(metodo)
        def envolvido(self, *args, **kwargs):
            self._gz_exigir_papel(papeis, metodo.__name__)
            return metodo(self, *args, **kwargs)
        envolvido._gz_papeis = papeis
        return envolvido
    return decorador


class GzClinicaPapeisMixin(models.AbstractModel):
    """Verificação de papel, compartilhada por quem precisa dela."""

    _name = "gz.clinica.papeis.mixin"
    _description = "Verificação de papel do usuário"

    @api.model
    def _gz_tem_papel(self, papel):
        grupo = PAPEIS.get(papel)
        return bool(grupo) and self.env.user.has_group(grupo)

    @api.model
    def _gz_papeis_do_usuario(self):
        return [p for p in PAPEIS if self._gz_tem_papel(p)]

    def _gz_exigir_papel(self, papeis, acao=""):
        """Levanta se o usuário não tem nenhum dos papéis exigidos.

        **O administrador do sistema passa por tudo, sempre.**

        `base.group_system` é o administrador do Odoo — quem configura
        o sistema inteiro. Ele já enxerga e altera qualquer modelo por
        ACL; barrá-lo numa ação da clínica seria teatro: bastaria abrir
        o registro e mudar o estado à mão.

        E é o que faz o "Administrador" sumir do assistente de perfis:
        administrador não é um papel da clínica ao lado de médico e
        recepção. É outra coisa, e vive em Configurações → Usuários,
        onde sempre viveu.

        A mensagem diz **de quem é a tarefa**, não só que faltou
        permissão: numa clínica, quem recebe a recusa geralmente sabe
        quem chamar, desde que o sistema diga.
        """
        if self.env.user.has_group("base.group_system"):
            return True
        if any(self._gz_tem_papel(p) for p in papeis):
            return True
        # O superusuário técnico (migrações, cron, dados) passa: são
        # operações do sistema, não de pessoas. `env.user` continua
        # sendo verificado para tudo que vem de gente.
        if self.env.su:
            return True
        esperados = " ou ".join(ROTULOS.get(p, p) for p in papeis)
        raise AccessError(_(
            "Esta ação é da %(papel)s.\n\nVocê está como: %(atual)s.\n\n"
            "Peça a quem tem o papel, ou solicite o acesso ao "
            "administrador."
        ) % {
            "papel": esperados,
            "atual": ", ".join(
                ROTULOS[p] for p in self._gz_papeis_do_usuario())
            or _("sem papel na clínica"),
        })


# NOTA DE ORDEM DE CARGA
#
# Este arquivo carrega PRIMEIRO em `models/__init__.py`, porque
# `consulta_fluxo` e `consentimento_autorizacao` importam `exige_papel`
# no topo.
#
# Por isso ele NÃO pode conter nada que faça `_inherit` de um modelo
# gz_* — o modelo ainda não existe no registry neste ponto, e o Odoo
# levanta `Model 'gz.clinica.consulta' does not exist in registry`,
# derrubando a instalação inteira.
#
# A imutabilidade do prontuário, que precisa desse `_inherit`, mora em
# `gz_prontuario_imutavel.py` e carrega DEPOIS de `consulta`.
