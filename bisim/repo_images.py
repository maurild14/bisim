"""Reviewed starter toolchains. Only the trusted launcher resolves these references."""

# Pin published manifests. The worker separately checks local image identity and isolation.
IMAGES = {
    "python": "python@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016",
    "javascript": "node@sha256:115c0283a4266dd3efe6c0cd3841738842d8fd66fb8b4fd2eebbaee2ff7d27b8",
    "go": "golang@sha256:1ae0735f00daffa3aaf1363a5184c0d2dc55c78e3db4ec70241cdac97bf84b59",
    "c": "gcc@sha256:ae5dd864170e7b0829922d8f25a9bf69443d304ef2b86aef6f86b858a4899779",
    "java": "eclipse-temurin@sha256:c07bb82e004a166b5d3d63b84ad70e2e822f228505e2e0c0b8dfdc2890d22f13",
    "ruby": "ruby@sha256:5b2b45b948109bda4e31dc35fa90a483baaa466bb8074641cab12fcdf5d22176",
    "php": "php@sha256:dd23a8c78d751a4cfca589f6909e2ce16fca8af7c37d287686a69d1d4bbd50c2",
    "rust": "rust@sha256:b8769b1979dc43609b76fbdedeef1cf9eab05958d18dea18cf8a73e6f50a4ba8",
    "csharp": "mcr.microsoft.com/dotnet/sdk@sha256:044eb0d119adb0b9f8a2a9ad039742d61aa70ff17a8e9d67648464250da0193e",
    "dart": "dart@sha256:95c84167b55b857e846ed1b5d3642003aabc9fc26c737130db1391245a739823",
    "swift": "swift@sha256:fa0727d39eaf549fc68baa39e3ad7fc661e1b4d9ee413f430899f32344957914",
}
IMAGES.update(typescript=IMAGES["javascript"], cpp=IMAGES["c"])
