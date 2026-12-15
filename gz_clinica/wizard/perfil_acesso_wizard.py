# -*- coding: utf-8 -*-
"""Assistente de perfil de acesso.

**O problema que resolve.** Atribuir papéis pelo caminho nativo exige ir
em Configurações → Usuários → Permissões, encontrar a seção certa entre
dezenas, e saber quais das cinco caixas marcar. Quem administra uma
clínica pequena não faz isso toda semana — e o que não se faz toda
semana se esquece.

O assistente pergunta **quem** e **qual função**, mostra o que vai
mudar, e aplica.

## Não substitui o mecanismo nativo

Ele **orquestra**: grava os mesmos `res.groups` que a tela de usuários
gravaria. Quem quiser ajuste fino continua indo lá, e o que estiver lá é
respeitado.

Isso importa porque um assistente que criasse mecanismo próprio de
permissão seria uma segunda fonte de verdade — e duas fontes divergem.

## Por que mostra antes de aplicar

Permissão é o tipo de coisa em que o erro só aparece depois: a pessoa
não consegue trabalhar, ou consegue demais. Ver a lista de menus e o
que ela passa a poder editar, **antes** de confirmar, é mais barato que
descobrir na segunda-feira.
"""
import logging

from odoo import _, api, fields, models
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)

#: Perfis prontos → grupos da clínica.
#:
#: Combinações, não papéis únicos: numa clínica pequena a mesma pessoa
#: costuma acumular funções, e o perfil "Recepção + Triagem" é mais
#: comum que qualquer um dos dois isolado.
#:
#: **Não há perfil "Administrador" aqui, e é deliberado.**
#:
#: Administrador não é um papel da clínica ao lado de médico e
#: recepção — é quem configura o sistema inteiro. Ele vive em
#: `base.group_system`, passa por todas as guardas de ação, e se
#: atribui em Configurações → Usuários, onde sempre viveu.
#:
#: Ter "Administrador" nesta lista sugeria que fosse um papel entre
#: outros, com escopo limitado à clínica. Não é.
PERFIS = {
    "recepcao": {
        "rotulo": "Recepcionista",
        "grupos": ["group_recepcao"],
        "inicio": ("gz_clinica.action_agendar_consulta", "Agenda"),
        "faz": "Agenda, check-in, lista de espera, cadastro de paciente, "
               "convênios e autorizações.",
        "nao_faz": "Não faz triagem, não abre prontuário para editar, "
                   "não acessa configuração.",
    },
    "recepcao_triagem": {
        "rotulo": "Recepção + Triagem",
        "grupos": ["group_recepcao", "group_enfermagem"],
        "inicio": ("gz_clinica.action_agendar_consulta", "Agenda"),
        "faz": "Tudo da recepção, mais triagem e sinais vitais.",
        "nao_faz": "Não finaliza atendimento, não acessa configuração.",
    },
    "enfermagem": {
        "rotulo": "Enfermagem / Técnico",
        "grupos": ["group_enfermagem"],
        "inicio": ("gz_clinica.action_aguardando_triagem",
                   "Aguardando triagem"),
        "faz": "Triagem, sinais vitais, chamar da fila.",
        "nao_faz": "Não agenda, não finaliza atendimento, não prescreve.",
    },
    "medico": {
        "rotulo": "Médico",
        "grupos": ["group_medico"],
        "inicio": ("gz_clinica.action_meus_atendimentos_medico",
                   "Meus atendimentos"),
        "faz": "Atende, prescreve, solicita exame, emite atestado, "
               "finaliza o prontuário.",
        "nao_faz": "Não vê odontologia, não vê configuração, não vê os "
                   "menus da recepção.",
    },
    "dentista": {
        "rotulo": "Dentista",
        "grupos": ["group_dentista"],
        "inicio": ("gz_clinica.action_meus_atendimentos_odonto",
                   "Meus atendimentos (odontologia)"),
        "faz": "Atende, odontograma, plano de tratamento, prescreve, "
               "finaliza o prontuário.",
        "nao_faz": "Não vê o consultório médico, não vê configuração.",
    },
    "medico_dentista": {
        "rotulo": "Médico e Dentista",
        "grupos": ["group_medico", "group_dentista"],
        "inicio": ("gz_clinica.action_meus_atendimentos_medico",
                   "Meus atendimentos"),
        "faz": "As duas especialidades — o caso do buco-maxilo.",
        "nao_faz": "Não vê configuração.",
    },
}


class GzPerfilAcessoWizard(models.TransientModel):
    _name = "gz.clinica.perfil.acesso.wizard"
    _description = "Definir perfil de acesso do usuário"

    user_id = fields.Many2one(
        "res.users", string="Usuário", required=True,
        domain=[("share", "=", False)],
        help="Só usuários internos. Paciente com acesso ao portal usa "
             "outro mecanismo.")
    perfil = fields.Selection(
        [(chave, dados["rotulo"]) for chave, dados in PERFIS.items()],
        string="Função na clínica", required=True, help="Função da pessoa na clínica. Define o que ela pode ver e fazer.")

    papeis_atuais = fields.Char(
        "Papéis hoje", compute="_compute_papeis_atuais", readonly=True, help="Papéis que a pessoa tem hoje.")
    o_que_faz = fields.Text(
        "Passa a poder", compute="_compute_previa", readonly=True, help="O que a pessoa passa a poder fazer com este perfil.")
    o_que_nao_faz = fields.Text(
        "Continua sem poder", compute="_compute_previa", readonly=True, help="O que continua fora do alcance dela — confira antes de aplicar.")
    tela_inicial = fields.Char(
        string="Ao entrar, cai em", compute="_compute_previa",
        help="A tela que a pessoa vê ao fazer login. Pode ser trocada "
             "depois em Configurações → Usuários → Preferências.")
    substitui = fields.Boolean(
        "Substituir papéis atuais", default=True,
        help="Marcado, os papéis de clínica atuais são trocados pelo "
             "perfil escolhido. Desmarcado, o perfil é ACRESCENTADO — "
             "útil quando alguém assume função adicional.")

    @api.depends("user_id")
    def _compute_papeis_atuais(self):
        for wizard in self:
            if not wizard.user_id:
                wizard.papeis_atuais = ""
                continue
            atuais = []
            # `group_gestor` continua APARECENDO nos papéis atuais —
            # quem configura precisa ver que a pessoa é administradora,
            # mesmo que o assistente não mexa nisso.
            for chave, nome in (
                    ("group_recepcao", "Recepção"),
                    ("group_enfermagem", "Enfermagem"),
                    ("group_medico", "Médico"),
                    ("group_dentista", "Dentista"),
                    ("group_gestor", "Administrador da clínica")):
                grupo = self.env.ref(
                    "gz_clinica.%s" % chave, raise_if_not_found=False)
                if grupo and grupo in wizard.user_id.group_ids:
                    atuais.append(nome)
            wizard.papeis_atuais = ", ".join(atuais) or _("nenhum")

    @api.depends("perfil")
    def _compute_previa(self):
        """Mostra a consequência ANTES de aplicar.

        Permissão é o tipo de coisa em que o erro só aparece depois — a
        pessoa não consegue trabalhar, ou consegue demais. Ver antes é
        mais barato que descobrir na segunda-feira.
        """
        for wizard in self:
            dados = PERFIS.get(wizard.perfil or "", {})
            wizard.o_que_faz = dados.get("faz", "")
            wizard.o_que_nao_faz = dados.get("nao_faz", "")
            wizard.tela_inicial = dados.get("inicio", ("", ""))[1]

    def action_aplicar(self):
        """Grava os `res.groups` nativos.

        Nada de mecanismo próprio: são os mesmos grupos que a tela de
        Configurações → Usuários gravaria. Um assistente com mecanismo
        paralelo seria segunda fonte de verdade, e duas fontes divergem.
        """
        self.ensure_one()
        dados = PERFIS.get(self.perfil)
        if not dados:
            raise UserError(_("Perfil desconhecido."))

        # `group_gestor` FORA da lista, de propósito.
        #
        # Com ele aqui, aplicar um perfil clínico a um administrador
        # com `substitui` marcado o REMOVERIA do grupo de gestão — e o
        # dono da clínica perderia o acesso administrativo ao ganhar o
        # papel de médico.
        #
        # O assistente cuida dos papéis CLÍNICOS. Administração se
        # atribui em Configurações → Usuários.
        todos_os_papeis = self.env["res.groups"]
        for chave in ("group_recepcao", "group_enfermagem", "group_medico",
                      "group_dentista"):
            grupo = self.env.ref(
                "gz_clinica.%s" % chave, raise_if_not_found=False)
            if grupo:
                todos_os_papeis |= grupo

        alvo = self.env["res.groups"]
        for chave in dados["grupos"]:
            grupo = self.env.ref(
                "gz_clinica.%s" % chave, raise_if_not_found=False)
            if not grupo:
                raise UserError(_(
                    "O grupo '%s' não existe. O módulo pode não ter sido "
                    "atualizado depois da última alteração de "
                    "segurança.") % chave)
            alvo |= grupo

        comandos = []
        if self.substitui:
            # Remove só os papéis DA CLÍNICA. Tirar outros grupos seria
            # desfazer configuração que não é nossa — e o usuário pode
            # ter acesso a vendas, estoque, o que for.
            for grupo in todos_os_papeis - alvo:
                comandos.append((3, grupo.id))
        for grupo in alvo:
            comandos.append((4, grupo.id))

        # `base.group_user` é pré-requisito: sem ele o usuário é externo
        # e não enxerga menu interno nenhum.
        interno = self.env.ref("base.group_user")
        if interno not in self.user_id.group_ids:
            comandos.append((4, interno.id))

        # `group_ids`, não `groups_id`: o campo foi RENOMEADO no
        # Odoo 19. Escrevi o nome antigo e o assistente inteiro estava
        # quebrado — `ValueError: Invalid field 'groups_id' in
        # 'res.users'` a cada uso.
        #
        # `gz_mcp` já usava o nome novo. Bastaria ter olhado.
        vals = {"group_ids": comandos}
        # Tela inicial do perfil (26/09/2026): quem chega amanhã entra
        # direto na tela do seu trabalho, não na lista de aplicativos.
        inicio = self.env.ref(dados.get("inicio", ("",))[0],
                              raise_if_not_found=False) \
            if dados.get("inicio") else None
        if inicio:
            vals["action_id"] = inicio.id
        self.user_id.sudo().write(vals)
        _logger.info(
            "GZ clínica: perfil '%s' aplicado a %s por %s.",
            self.perfil, self.user_id.login, self.env.user.login)

        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "title": _("Perfil aplicado"),
                "message": _(
                    "%(user)s agora é %(perfil)s. Peça para recarregar a "
                    "página — os menus só mudam depois disso."
                ) % {"user": self.user_id.name,
                     "perfil": dados["rotulo"]},
                "type": "success",
                "sticky": True,
            },
        }
