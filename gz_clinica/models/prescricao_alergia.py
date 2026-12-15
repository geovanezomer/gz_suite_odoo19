# -*- coding: utf-8 -*-
"""Alerta de alergia na prescrição.

**A lacuna que isto fecha.** A alergia já era cadastrada em dois
lugares — `paciente.alergias` (texto) e os campos `anam_alergia_*` da
triagem —, e a prescrição **não consultava nenhum dos dois**. Um
paciente com alergia a penicilina marcada na triagem podia receber
amoxicilina sem nenhum aviso.

Os três módulos de clínica que serviram de referência também não
cruzam. O `inom` tem um campo `allergy_warning` de texto livre, digitado
à mão — pior que não ter, porque parece proteção e depende de alguém
lembrar.

## Por que avisar e não bloquear

Alergia relatada não é contraindicação absoluta: há reação leve, há
relato antigo, há caso em que o profissional decide prescrever mesmo
assim com acompanhamento. Bloquear faria o médico contornar o sistema —
e sistema contornado deixa de registrar qualquer coisa.

O alerta é **visível, específico e registrado no chatter**. A decisão
continua sendo de quem prescreve, mas passa a ser uma decisão, não um
descuido.

## Por que a busca é por substância e não por medicamento

O campo `medicamento` é texto livre — "Amoxicilina 500mg", "Amoxil",
"amoxicilina + clavulanato". Comparar nome com nome não encontraria.

O que funciona é uma tabela de **substância → nomes que a contêm**,
consultada por normalização (sem acento, minúsculo, sem pontuação). Não
é exaustiva e não pretende ser: cobre as alergias que a triagem já
pergunta, que são as prevalentes, e o campo livre `anam_alergia_outras`
entra por busca de palavra.

Falso negativo é possível e está assumido — o alerta **complementa** a
avaliação clínica, não a substitui. É por isso que a mensagem diz o que
encontrou, e não "seguro para prescrever".
"""
import logging
import re
import unicodedata

from odoo import _, api, fields, models

_logger = logging.getLogger(__name__)


def _normalizar(texto):
    """Minúsculo, sem acento e sem pontuação.

    "Amoxicilina 500mg" e "amoxicilina" precisam casar; "AAS" e "a.a.s."
    também.
    """
    if not texto:
        return ""
    sem_acento = unicodedata.normalize("NFKD", str(texto))
    sem_acento = "".join(c for c in sem_acento if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9 ]", " ", sem_acento.lower())


class GzClinicaSubstanciaAlergenica(models.Model):
    """Substância alergênica e os nomes comerciais que a contêm.

    Tabela editável de propósito. A clínica conhece o próprio receituário
    melhor que qualquer lista embutida, e uma marca nova aparece toda
    semana — deixar isso no código exigiria deploy para acompanhar.
    """

    _name = "gz.clinica.substancia.alergenica"
    _description = "Substância alergênica e nomes relacionados"
    _order = "grupo, name"

    name = fields.Char("Substância", required=True, index=True, help="Substância conferida contra as alergias do paciente na prescrição.")
    grupo = fields.Selection(
        [("penicilina", "Penicilinas e derivados"),
         ("aine", "Dipirona e anti-inflamatórios"),
         ("anestesico", "Anestésicos locais"),
         ("latex", "Látex"),
         ("outro", "Outro")],
        string="Grupo", required=True, default="outro",
        help="Liga a substância ao campo correspondente da triagem.")
    termos = fields.Text(
        "Nomes e marcas", required=True,
        help="Um por linha. Nomes comerciais e variações que contêm esta "
             "substância. A busca ignora acento, maiúscula e pontuação.")
    active = fields.Boolean(default=True)

    _name_unico = models.Constraint(
        "unique(name)", "Já existe uma substância com este nome.")

    def gz_termos(self):
        """Termos normalizados desta substância."""
        self.ensure_one()
        return [t for t in (
            _normalizar(linha).strip()
            for linha in (self.termos or "").splitlines()) if t]


class GzClinicaPrescricaoAlergia(models.Model):
    _inherit = "gz.clinica.prescricao"

    gz_alerta_alergia = fields.Html(
        "Alerta de alergia", compute="_compute_alerta_alergia",
        help="Cruzamento entre os itens prescritos e as alergias "
             "registradas na triagem e no cadastro do paciente.")
    gz_tem_alerta_alergia = fields.Boolean(
        compute="_compute_alerta_alergia",
        help="Usado para destacar o aviso na tela.")

    @api.depends("paciente_id", "item_ids.medicamento")
    def _compute_alerta_alergia(self):
        for prescricao in self:
            achados = prescricao._gz_conflitos_de_alergia()
            prescricao.gz_tem_alerta_alergia = bool(achados)
            prescricao.gz_alerta_alergia = (
                prescricao._gz_texto_do_alerta(achados) if achados else False)

    def _gz_conflitos_de_alergia(self):
        """Itens prescritos que casam com alguma alergia registrada.

        Devolve lista de ``{"medicamento", "alergia", "origem"}``.

        A origem importa na leitura: alergia da triagem foi perguntada
        nesta consulta; do cadastro pode ser antiga. Quem lê decide o
        peso de cada uma.
        """
        self.ensure_one()
        if not self.paciente_id or not self.item_ids:
            return []

        alergias = self._gz_alergias_do_paciente()
        if not alergias:
            return []

        achados = []
        for item in self.item_ids:
            texto = _normalizar(item.medicamento)
            if not texto:
                continue
            for termo, rotulo, origem in alergias:
                if termo and termo in texto:
                    achados.append({
                        "medicamento": item.medicamento,
                        "alergia": rotulo,
                        "origem": origem,
                    })
                    break  # um alerta por item basta para chamar atenção
        return achados

    def _gz_alergias_do_paciente(self):
        """Termos a procurar, com o rótulo e a origem de cada um.

        Três fontes, e a ordem é do mais específico ao mais vago:

        1. campos ``anam_alergia_*`` da triagem — estruturados, e é onde
           a informação é mais confiável porque foi perguntada;
        2. ``anam_alergia_outras`` — texto livre da triagem;
        3. ``paciente.alergias`` — texto livre do cadastro, que pode ser
           antigo.
        """
        self.ensure_one()
        Substancia = self.env["gz.clinica.substancia.alergenica"]
        alergias = []

        triagem = self._gz_triagem_da_consulta()
        if triagem:
            mapa = {
                "penicilina": (triagem.anam_alergia_penicilina, "penicilina"),
                "aine": (triagem.anam_alergia_dipirona,
                         "dipirona ou anti-inflamatórios"),
                "anestesico": (triagem.anam_alergia_anestesico,
                               "anestésico local"),
                "latex": (triagem.anam_alergia_latex, "látex"),
            }
            # UM `search` para todos os grupos marcados, não um por
            # grupo. A versão anterior fazia até quatro consultas por
            # prescrição — e o campo é `compute`, então recalcula a cada
            # abertura de formulário e a cada linha adicionada.
            #
            # Numa listagem de cem prescrições isso eram quatrocentas
            # consultas para responder o que uma responde.
            marcados = [g for g, (marcado, _r) in mapa.items() if marcado]
            if marcados:
                for substancia in Substancia.search(
                        [("grupo", "in", marcados)]):
                    rotulo = mapa[substancia.grupo][1]
                    for termo in substancia.gz_termos():
                        alergias.append((termo, rotulo, _("triagem")))

            for palavra in self._gz_palavras(triagem.anam_alergia_outras):
                alergias.append(
                    (palavra, triagem.anam_alergia_outras, _("triagem")))

        for palavra in self._gz_palavras(self.paciente_id.alergias):
            alergias.append(
                (palavra, self.paciente_id.alergias, _("cadastro")))

        return alergias

    @api.model
    def _gz_palavras(self, texto):
        """Palavras significativas de um campo livre de alergia.

        Filtra as curtas: "de", "a", "ao" casariam com quase tudo e
        produziriam alerta em toda prescrição — e alerta que sempre
        aparece deixa de ser lido.
        """
        return [p for p in _normalizar(texto).split() if len(p) >= 4]

    def _gz_triagem_da_consulta(self):
        """Triagem ligada à consulta desta prescrição, se houver."""
        self.ensure_one()
        if not self.consulta_id:
            return False
        # `self.env[...]`, não `env.get()`: `gz.clinica.triagem` mora
        # NESTE módulo. A guarda protegia contra o modelo não existir —
        # e se ele não existir, o módulo não carregou, e este método
        # nunca é chamado.
        #
        # `env.get()` para modelo do próprio módulo é código morto que
        # finge robustez, e esconde erro de digitação no nome: um
        # `gz.clinica.triagen` devolveria None em silêncio para sempre.
        #
        # Pego por `TestPadraoCrons` do gz_addons, que varre o
        # portfólio inteiro procurando este padrão.
        return self.env["gz.clinica.triagem"].search(
            [("consulta_id", "=", self.consulta_id.id)],
            order="id desc", limit=1)

    def _gz_texto_do_alerta(self, achados):
        """Mensagem que diz O QUE foi encontrado, não um genérico.

        "Atenção: verifique alergias" não ajuda ninguém. "Amoxicilina —
        paciente relatou alergia a penicilina (triagem)" é acionável.
        """
        linhas = "".join(
            "<li><b>%(med)s</b> — alergia relatada a %(alergia)s "
            "<i>(%(origem)s)</i></li>" % {
                "med": a["medicamento"],
                "alergia": a["alergia"],
                "origem": a["origem"],
            } for a in achados)
        return _(
            "<div class='alert alert-danger mb-0'>"
            "<b>⚠ Possível conflito com alergia registrada</b>"
            "<ul class='mb-1'>%(linhas)s</ul>"
            "<small>A conferência é por nome e <b>não é exaustiva</b> — "
            "a ausência de alerta não atesta segurança. A decisão de "
            "prescrever continua sendo clínica; ao confirmar, o motivo "
            "fica registrado.</small></div>"
        ) % {"linhas": linhas}

    # ── Registro da decisão ──────────────────────────────────────────

    def action_gz_confirmar_apesar_da_alergia(self):
        """Registra que o profissional viu o alerta e decidiu prescrever.

        Sem isto o alerta seria só um enfeite na tela: ninguém saberia
        depois se foi lido. Com o registro no chatter, a prescrição
        deixa de ser descuido e passa a ser decisão documentada — que é
        o que protege o paciente e também o profissional.
        """
        self.ensure_one()
        achados = self._gz_conflitos_de_alergia()
        if not achados:
            return True
        itens = ", ".join(a["medicamento"] for a in achados)
        self.message_post(body=_(
            "<b>Alerta de alergia reconhecido.</b><br/>"
            "%(usuario)s revisou o conflito em: %(itens)s — e manteve a "
            "prescrição."
        ) % {"usuario": self.env.user.name, "itens": itens})
        return True
