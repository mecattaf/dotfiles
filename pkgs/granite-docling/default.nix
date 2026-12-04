{
  lib,
  stdenv,
  stdenvNoCC,
  makeWrapper,
  autoPatchelfHook,
  fetchurl,
  python313Packages,
  torchRocm,
}:
# Granite Docling V2 (page image to DocLang) on the gfx1151 ROCm PyTorch build:
# the reference runtime for the DocLang academic OCR trial (Tom, 2026-12-03).
#
# Transformers learned the architecture in 5.23.0 (huggingface/transformers
# #49012); nixpkgs carries 5.5.4, so transformers and the three packages its
# import-time version check needs (huggingface-hub >= 1.31, tokenizers >= 0.23.1)
# come from pinned PyPI wheels. DocLang validation (the reference XSD and
# Schematron, Saxon/C backend) and the DocLang to Markdown/JSON deserializer
# (docling-core 2.109.0, the release that tracks DocLang 0.10) are pinned the
# same way. Torch, torchvision and Triton are the D3 bundle (ROCm 10.1.0,
# torch 2.13.0) that strix-coordinator already runs; it stays out of nixpkgs'
# Python fixpoint exactly as in pkgs/vllm-srun.
let
  py = python313Packages;
  inherit (py.python) sitePackages;

  pypiWheel =
    {
      pname,
      version,
      url,
      hash,
      dependencies ? [ ],
      imports,
      extra ? { },
    }:
    py.buildPythonPackage (
      {
        inherit pname version dependencies;
        format = "wheel";
        src = fetchurl { inherit url hash; };
        # The pins below are a reviewed set; a nixpkgs neighbour one minor
        # behind (click, pydantic-settings) satisfies what the code uses.
        dontCheckRuntimeDeps = true;
        pythonImportsCheck = imports;
      }
      // extra
    );

  huggingfaceHub = pypiWheel {
    pname = "huggingface-hub";
    version = "1.33.0";
    url = "https://files.pythonhosted.org/packages/fc/16/963096d224b80909432dc16561a615fd33d2d13beef3ce4c63fa25e40867/huggingface_hub-1.33.0-py3-none-any.whl";
    hash = "sha256-BOQ0sG4QDt286aboF9cmk6eISxCnm9Z6tICA1cB+uJk=";
    dependencies = with py; [
      click
      filelock
      fsspec
      hf-xet
      httpx
      packaging
      pyyaml
      tqdm
      typing-extensions
    ];
    imports = [ "huggingface_hub" ];
  };

  tokenizers = pypiWheel {
    pname = "tokenizers";
    version = "0.23.1";
    url = "https://files.pythonhosted.org/packages/0d/d5/1353e5f677ec27c2494fb6a6725e82d56c985f53e90ec511369e7e4f02c6/tokenizers-0.23.1-cp310-abi3-manylinux_2_17_x86_64.manylinux2014_x86_64.whl";
    hash = "sha256-UHW0BQBkFeoUipktCTaZxm6wGVK/WfTVcnCJqYvaRaQ=";
    dependencies = [ huggingfaceHub ];
    imports = [ "tokenizers" ];
    extra = {
      nativeBuildInputs = [ autoPatchelfHook ];
      buildInputs = [ stdenv.cc.cc.lib ];
    };
  };

  transformers = pypiWheel {
    pname = "transformers";
    version = "5.23.0";
    url = "https://files.pythonhosted.org/packages/bf/62/8c06b0b932cc9a5dac7ce48bf23737107143e75f9b20fd99e97dde1463c3/transformers-5.23.0-py3-none-any.whl";
    hash = "sha256-AY6C/QdJCtW7WEFPZeMVdgM9x/Nr7RDFdIQ/abkJkb8=";
    dependencies = with py; [
      huggingfaceHub
      numpy
      packaging
      pyyaml
      regex
      safetensors
      tokenizers
      tqdm
      typer
    ];
    # Importing the model classes needs torch, which joins only at run time.
    imports = [ "transformers" ];
  };

  doclang = pypiWheel {
    pname = "doclang";
    version = "0.10.1";
    url = "https://files.pythonhosted.org/packages/34/3c/82c655c0d9d2034745083492c6c798cc1977f7bc2595acde7e92213ab1f1/doclang-0.10.1-py3-none-any.whl";
    hash = "sha256-jFwLLYkv0BuwXcnhFYcgzFplK1ZZJoFSPFkM7/lPru4=";
    dependencies = with py; [
      lxml
      saxonche
      typer
    ];
    imports = [
      "doclang"
      "doclang.backends.saxonche"
    ];
  };

  doclingCore = pypiWheel {
    pname = "docling-core";
    version = "2.109.0";
    url = "https://files.pythonhosted.org/packages/02/be/5c4c24586e14aaf5aa787541d83f6e056764ef4dcce120f3ff1995d6b722/docling_core-2.109.0-py3-none-any.whl";
    hash = "sha256-sdz0SiiFYfHWbY15/LvYjF41ulGsr/GETMW+GF5LF4I=";
    dependencies = with py; [
      defusedxml
      doclang
      jsonref
      jsonschema
      latex2mathml
      pandas
      pillow
      pydantic
      pydantic-settings
      pyyaml
      requests
      tabulate
      typer
      typing-extensions
    ];
    imports = [ "docling_core.transforms.deserializer.doclang" ];
  };

  # Everything but torch: torch, torchvision and triton come first on the
  # path from the pinned ROCm bundle.
  pythonPath = py.makePythonPath (
    [
      transformers
      doclingCore
      doclang
    ]
    ++ (with py; [
      pypdfium2
      pillow
      numpy
      jinja2
      filelock
      fsspec
      networkx
      sympy
      typing-extensions
    ])
  );
  runtimePythonPath = "${torchRocm.sitePackages}:${pythonPath}";
in
stdenvNoCC.mkDerivation {
  pname = "granite-docling";
  version = "0.2.0";
  src = ./.;

  nativeBuildInputs = [ makeWrapper ];

  doCheck = true;
  # No GPU and no weights in the sandbox: import the whole runtime against the
  # pinned set, check that exactly one huggingface-hub is importable, and
  # drive the DocLang validator and deserializer on a minimal document.
  checkPhase = ''
    runHook preCheck
    export HOME=$TMPDIR PYTHONNOUSERSITE=1 HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1
    export LD_LIBRARY_PATH=${torchRocm.rocmRuntimeEnv.LD_LIBRARY_PATH}
    PYTHONPATH=$PWD:${runtimePythonPath} ${py.python.interpreter} - <<'EOF'
    import huggingface_hub, tokenizers, transformers, torch, torchvision
    assert transformers.__version__ == "5.23.0", transformers.__version__
    assert huggingface_hub.__version__ == "1.33.0", huggingface_hub.__version__
    assert tokenizers.__version__ == "0.23.1", tokenizers.__version__
    assert "rocm" in torch.__version__, torch.__version__
    from transformers import AutoModelForImageTextToText, AutoProcessor
    from transformers.models.granite_docling import (
        GraniteDoclingForConditionalGeneration,
        GraniteDoclingProcessor,
    )
    import pathlib, granite_docling
    assert granite_docling.parse_pages("1-3,7", 9) == [1, 2, 3, 7]
    pathlib.Path("list.tsv").write_text("# comment\n/a/x.pdf\t2-3\n/b/y.pdf\n")
    assert granite_docling.read_job_list("list.tsv") == [("/a/x.pdf", "2-3", None), ("/b/y.pdf", None, None)]
    pathlib.Path("list3.tsv").write_text("/a/x.pdf\t1-2\tABC\n")
    assert granite_docling.read_job_list("list3.tsv") == [("/a/x.pdf", "1-2", "abc")]
    try:
        granite_docling.guard_output(pathlib.Path("/a/out"), [{"path": "/a/x.pdf"}])
        raise AssertionError("an output inside a source directory was accepted")
    except SystemExit:
        pass
    granite_docling.guard_output(pathlib.Path("/c/out"), [{"path": "/a/x.pdf"}])
    doc = pathlib.Path("probe.dclg")
    doc.write_text('<doclang version="0.10"><heading level="1">Granite</heading><text>DocLang probe.</text></doclang>')
    result = granite_docling.validate_file(doc)
    assert result["valid"], result
    exported = granite_docling.export(doc.read_text(), pathlib.Path("probe"))
    assert "export_error" not in exported, exported
    assert "DocLang probe." in pathlib.Path("probe.md").read_text()
    # Markdown rendering: tables, lists, furniture, front matter, invalid input.
    import doclang_md
    page = ('<doclang><page_header><location value="1"/>J. Test</page_header>'
            '<heading level="2">Results</heading><text>A <formula>x^2</formula> term.</text>'
            '<table><caption>Table 1. T</caption><ched/>a<lcel/><nl/><fcel/>1|2<fcel/>3<nl/></table>'
            '<list class="ordered"><ldiv/>one<ldiv/>two</list><text>unclosed</doclang>')
    md = doclang_md.to_markdown(page, {"pdf_sha256": "00", "page": 3})
    for want in ('page: 3', '<!-- page_header: J. Test -->', '## Results', 'A $x^2$ term.',
                 'Table 1. T', '| a |  |', '| 1\\|2 | 3 |', '1. one', '2. two', 'unclosed'):
        assert want in md, (want, md)
    marked = doclang_md.to_markdown('<doclang><list><ldiv/><marker>1.</marker>first<ldiv/><marker>(b)</marker>second</list></doclang>')
    assert "1. first" in marked and "1. 1." not in marked and "- (b) second" in marked, marked
    # Loop guard: exact repetition is caught, ordinary varied output is not.
    import numpy as np
    guard = granite_docling.DecodeGuard(0, 0, None, np.array([7]), window=64)
    assert guard.periodic(list(range(100, 400))) is None
    assert guard.periodic(list(range(100, 140)) + [5, 6, 7, 8] * 40) == 3
    assert guard.periodic([9, 7, 8] * 30) is None  # too short once location ids are dropped
    granite_docling.atomic_write(pathlib.Path("atomic.txt"), "whole")
    assert pathlib.Path("atomic.txt").read_text() == "whole"
    assert abs(granite_docling.parse_until("2h") - __import__("time").time() - 7200) < 5
    print("granite-docling check:", result, exported)
    EOF
    runHook postCheck
  '';

  installPhase = ''
    runHook preInstall
    mkdir -p $out/bin $out/libexec/granite-docling
    cp granite_docling.py doclang_md.py $out/libexec/granite-docling/
    makeWrapper ${py.python.interpreter} $out/bin/granite-docling \
      --add-flags "$out/libexec/granite-docling/granite_docling.py" \
      --set PYTHONPATH "$out/libexec/granite-docling:${runtimePythonPath}" \
      --prefix LD_LIBRARY_PATH : ${torchRocm.rocmRuntimeEnv.LD_LIBRARY_PATH} \
      --set CC ${stdenv.cc}/bin/cc \
      --set PYTHONNOUSERSITE 1 \
      --set HF_HUB_OFFLINE 1 \
      --set TRANSFORMERS_OFFLINE 1 \
      --set TOKENIZERS_PARALLELISM false \
      --set GRANITE_DOCLING_STORE $out \
      --set GRANITE_DOCLING_CATALOG ${../../lib/document-models.json} \
      --set-default GRANITE_DOCLING_MODEL /var/lib/local-models/granite-docling-v2-2b-bf16
    runHook postInstall
  '';

  passthru = {
    inherit
      torchRocm
      transformers
      doclingCore
      doclang
      runtimePythonPath
      ;
  };

  meta = {
    description = "Granite Docling V2 page-to-DocLang batch converter on the gfx1151 ROCm PyTorch build";
    license = lib.licenses.asl20;
    platforms = [ "x86_64-linux" ];
    mainProgram = "granite-docling";
  };
}
