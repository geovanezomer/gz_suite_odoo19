# Copyright (C) 2026 GZ Consultoria
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).
"""O rastro do atendimento na ficha do paciente (OBS-1, 2010b).

Só uma função, sem modelo: os documentos clínicos (consulta, receita, exame, atestado,
odontograma, plano de tratamento) a importam sem mexer na ordem de carga das classes que estendem
o `mail` (`mail_message_clinico.py`). A mensagem nasce registro clínico pelo contexto
`gz_registro_clinico` e fica protegida como qualquer outra (`mail_message_clinico`).
"""


def registrar_na_ficha(origem, paciente, corpo, operacao="write"):
    """O rastro do atendimento na ficha do paciente: nota interna, registro clínico, autor = quem
    gravou `origem` (OBS-1, 2010b).

    Postado COMO o usuário, o `mail` exige escrita no contato (`_mail_post_access = 'write'`), e o
    médico ou o dentista sem "Criação de contatos" (`base.group_partner_manager`) recebiam
    AccessError ao gravar a evolução, emitir a receita, o exame, o atestado, o odontograma, o plano.
    O acesso que vale é o do documento clínico que a pessoa acabou de gravar: conferido aqui
    (`origem.check_access(operacao)`, o mesmo que a gravação exigiu) ANTES do `sudo`; a ficha do
    paciente continua fechada para quem não a edita. Função, e não método: não se chama por RPC.

    I1-M1 (2010b): o documento clínico aceita um `paciente_id` que o usuário não lê (o ORM não
    confere a leitura do Many2one no `create`), e o `sudo` abaixo postava a nota na ficha de um
    paciente de OUTRA unidade — registro clínico que ninguém apaga. Por isso o PACIENTE também é
    conferido, no ambiente de quem chamou (`origem.env`), antes do `sudo`: quem não lê o paciente
    não deixa rastro na ficha dele (AccessError, e a gravação do documento é desfeita).
    """
    if not paciente:
        return paciente.env["mail.message"]
    origem.check_access(operacao)
    paciente.with_env(origem.env).check_access("read")
    return paciente.sudo().with_context(gz_registro_clinico=True).message_post(
        body=corpo, message_type="comment", subtype_xmlid="mail.mt_note",
        author_id=origem.env.user.partner_id.id)
