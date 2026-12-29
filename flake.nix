{
  description = "Blood command-line utilities for x86-64 Linux";
  inputs.nixpkgs.url = "github:NixOS/nixpkgs/nixos-unstable";
  outputs =
    { nixpkgs, ... }:
    let
      system = "x86_64-linux";
      pkgs = nixpkgs.legacyPackages.${system};
      inherit (pkgs) lib;
      llvm = pkgs.llvmPackages_21;
      compiler = pkgs.stdenvNoCC.mkDerivation {
        pname = "blood";
        version = "0.0.19";
        src = pkgs.fetchurl {
          url = "https://github.com/anomalyco/blood/releases/download/v0.0.19/blood-0.0.19-linux-x86_64.tar.gz";
          sha256 = "1ed9c1a22f26a5de04901a0cd2ac4e5dc86fc74dc1151231d30cc01f88a1b9c8";
        };
        nativeBuildInputs = [ pkgs.autoPatchelfHook ];
        sourceRoot = ".";
        dontStrip = true;
        installPhase = ''
          mkdir -p $out/bin
          cp -r blood share $out/bin/
        '';
      };
      upstream = pkgs.fetchurl {
        name = "upstream.tar.gz";
        url = "https://codeload.github.com/anomalyco/blood/tar.gz/refs/tags/v0.0.19";
        sha256 = "3e63ea13f5e72df13263e733975a7276aa9685b774a0806da41d4df758cc7859";
      };
      # Blood binds its std-store to the executable image. Rebuild it after
      # autoPatchelf has changed the interpreter in the release compiler.
      sysroot =
        pkgs.runCommand "blood-std-store"
          {
            nativeBuildInputs = [
              compiler
              llvm.clang
            ];
          }
          ''
            export HOME="$TMPDIR" BLOOD_JOBS=2 BLOOD_THREADS=2 BLOOD_CC="$(command -v clang)"
            tar xf ${upstream}
            cd blood-0.0.19
            blood build --std-store "$out"
          '';
      blood = pkgs.writeShellScriptBin "blood" ''
        export BLOOD_STD_STORE=${sysroot}
        exec ${compiler}/bin/blood "$@"
      '';
      names = [
        "base64"
        "cat"
        "cut"
        "find"
        "head"
        "jq"
        "ls"
        "nl"
        "sed"
        "sort"
        "tail"
        "wc"
      ];
      build =
        name:
        let
          external = builtins.elem name [
            "sed"
            "jq"
            "wc"
          ];
        in
        pkgs.stdenvNoCC.mkDerivation {
          pname = "blood-${name}";
          version = if name == "tar" then "0.2.0" else "0.1.0";
          src = if external then upstream else ./src + "/${name}";
          nativeBuildInputs = [
            blood
            llvm.clang
            llvm.lld
            pkgs.patchelf
          ];
          patches =
            lib.optional (name == "sed") ./src/sed/fast-path.patch
            ++ lib.optional (name == "wc") ./src/wc/stdin.patch;
          buildPhase = ''
            export HOME="$TMPDIR" BLOOD_CC="$(command -v clang)"
            export BLOOD_JOBS=2 BLOOD_THREADS=2 BLOOD_JOBSERVER=off BLOOD_DAEMON=0
            export BLOOD_CPU=x86-64-v3
            mkdir -p "$out/bin"
            ${lib.optionalString (name == "sed" || name == "tar") ''
              clang -O2 -fPIE -c ${./src/sed/static-glibc.c} -o "$TMPDIR/shim.o"
              export BLOOD_DIRECT_LD=0 BLOOD_LTO=off
              export NIX_CFLAGS_LINK="-static-pie -L${pkgs.glibc.static}/lib -Wl,--wrap=dlsym $TMPDIR/shim.o"
            ''}
            blood --db "$TMPDIR/db" build ${lib.optionalString external "b${name}.main"} --release ${
              lib.optionalString (name == "jq") "--opt 3 --lto thin"
            } -o "$out/bin/b${name}"
            ${lib.optionalString (name == "tar") ''ln -s btar "$out/bin/tar"''}
          '';
          dontInstall = true;
        };
      sort = pkgs.stdenvNoCC.mkDerivation {
        pname = "bsort";
        version = "0.1.1";
        src = pkgs.fetchurl {
          url = "https://anoma.ly/release/bsort/files/a180e03b5e528ca3e602b06e2888aee75a231f3144dee4a0ba9c67f97fb912ee/bsort-0.1.1-linux-x64-baseline.tar.gz";
          sha256 = "a180e03b5e528ca3e602b06e2888aee75a231f3144dee4a0ba9c67f97fb912ee";
        };
        sourceRoot = ".";
        nativeBuildInputs = [ pkgs.autoPatchelfHook ];
        installPhase = ''
          install -Dm755 bsort "$out/bin/bsort"
          install -Dm644 LICENSE "$out/share/licenses/bsort/LICENSE"
        '';
      };
      tools = lib.genAttrs names (n: if n == "sort" then sort else build n);
      tar = build "tar";
      bgrep = pkgs.stdenvNoCC.mkDerivation {
        pname = "bgrep";
        version = "0.1.9";
        src = upstream;
        nativeBuildInputs = [
          blood
          llvm.clang
          llvm.lld
          pkgs.patchelf
        ];
        patches = [ ./src/grep/grep-mode.patch ];
        buildPhase = ''
          export HOME="$TMPDIR" BLOOD_CC="$(command -v clang)"
          export BLOOD_JOBS=2 BLOOD_THREADS=2 BLOOD_JOBSERVER=off BLOOD_DAEMON=0
          export BLOOD_CPU=x86-64-v3
          mkdir -p "$out/bin"
          blood --db "$TMPDIR/db" build bgrep.main --release -o "$out/bin/bgrep"
          ln -s bgrep "$out/bin/grep"
          ln -s bgrep "$out/bin/egrep"
          ln -s bgrep "$out/bin/fgrep"
        '';
        dontInstall = true;
      };
      bundle = pkgs.symlinkJoin {
        name = "blood-utils";
        paths = builtins.attrValues tools;
      };
      replacements = pkgs.runCommand "blood-utils-replacements" { } ''
        mkdir -p "$out/bin"
        for name in ${lib.concatStringsSep " " names}; do
          ln -s "${bundle}/bin/b$name" "$out/bin/$name"
        done
      '';
    in
    {
      apps.${system} = lib.mapAttrs (name: package: {
        type = "app";
        program = "${package}/bin/b${name}";
        meta.description = "Run the Blood implementation of ${name}";
      }) (tools // { inherit tar; }) // {
        bgrep = {
          type = "app";
          program = "${bgrep}/bin/bgrep";
          meta.description = "Run the Blood implementation of bgrep";
        };
      };
      packages.${system} = tools // {
        default = bundle;
        inherit blood replacements tar bgrep;
        coverage = import ./tests/fuzz { inherit pkgs; };
      };
      checks.${system} = {
        grep =
          pkgs.runCommand "bgrep-grep-compat"
            {
              nativeBuildInputs = [
                pkgs.python3
                pkgs.gnugrep
              ];
            }
            ''
              python3 ${./tests/grep_compat.py} ${bgrep}/bin/bgrep ${pkgs.gnugrep}/bin/grep
              touch "$out"
            '';
        grep-fuzz =
          pkgs.runCommand "bgrep-grep-fuzz"
            {
              nativeBuildInputs = [
                pkgs.python3
                pkgs.gnugrep
              ];
            }
            ''
              python3 ${./tests/fuzz_grep.py} ${bgrep}/bin/bgrep ${pkgs.gnugrep}/bin/grep 1 300
              touch "$out"
            '';
        tar =
          pkgs.runCommand "btar-interop"
            {
              nativeBuildInputs = [
                pkgs.python3
                pkgs.gnutar
                pkgs.gzip
                pkgs.xz
                pkgs.zstd
              ];
            }
            ''
              python3 ${./src/tar/tests/test_cli.py} ${tar}/bin/btar --gnu ${pkgs.gnutar}/bin/tar
              touch "$out"
            '';
        parity =
          pkgs.runCommand "blood-utils-parity"
            {
              nativeBuildInputs = [
                pkgs.python3
                pkgs.coreutils
                pkgs.findutils
                pkgs.gnused
                pkgs.jq
              ];
            }
            ''
              python3 ${./tests/compare.py} ${bundle}
              python3 ${./tests/fuzz/regressions.py} ${bundle}
              python3 ${./tests/compare.py} ${replacements} --unprefixed --large
              touch "$out"
            '';
      };
      devShells.${system}.default = pkgs.mkShellNoCC {
        packages = [
          blood
          llvm.clang
          llvm.lld
          pkgs.python3
          pkgs.jq
          pkgs.findutils
          pkgs.gnused
          pkgs.gnugrep
          pkgs.gnutar
          pkgs.gzip
          pkgs.xz
          pkgs.zstd
          pkgs.coreutils
        ];

        BLOOD_CC = "${llvm.clang}/bin/clang";
      };
    };
}
