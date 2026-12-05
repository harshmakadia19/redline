from datetime import date

from pydantic import AnyHttpUrl, BaseModel, ConfigDict, Field


class FilingSection(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    section_id: str = Field(min_length=1)
    title: str = Field(min_length=1)
    text: str = Field(min_length=1)


class FilingRecord(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    cik: str = Field(pattern=r"^\d{1,10}$")
    company_name: str = Field(min_length=1)
    form: str = Field(default="10-K", min_length=1)
    filing_date: date
    accession_number: str = Field(min_length=1)
    filing_url: AnyHttpUrl
    sections: list[FilingSection] = Field(default_factory=list)
