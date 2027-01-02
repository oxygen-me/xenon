"""Editor policy for shared, verified media output staging."""

from xenon.features.editing.domain.models import ExportRequest
from xenon.features.editing.validation.request import validate_edit_request
from xenon.shared.files.media_output import StagedMediaOutput


class EditOutputTransaction(StagedMediaOutput):
    def __init__(self, request: ExportRequest):
        super().__init__(request, validate_edit_request,
                         auxiliary_pattern=r"(?:video-|audio-)?segment-[0-9]{8,}\.nut|(?:sequence|video|audio)\.ffconcat")
