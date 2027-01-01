from packaging.version import Version
from pydantic import BaseModel, ConfigDict


class SeenData(BaseModel):
    """Data for when you want to see you've seen an os/package/arch combination."""

    os: str
    arch: str
    package_type: str

    model_config = ConfigDict(extra="ignore")


class LinkData(BaseModel):
    """Full data for a link."""

    os: str
    arch: str
    package_type: str
    url: str
    version: Version

    model_config = ConfigDict(arbitrary_types_allowed=True)

    def __hash__(self) -> int:
        return hash((self.os, self.arch, self.package_type, self.url, self.version))


class VerificationFiles(BaseModel):
    """Availability reported by LiveHybrid, not local verification results."""

    sha512: bool | None
    signature: bool | None

    @classmethod
    def from_feed(cls, metadata: str, package_path: str) -> "VerificationFiles":
        if not metadata:
            return cls(sha512=None, signature=None)
        tokens = set(metadata.split())
        return cls(
            sha512="sha512" in tokens and f"sha512!{package_path}" not in tokens,
            signature="sig" in tokens and f"sig!{package_path}" not in tokens,
        )
