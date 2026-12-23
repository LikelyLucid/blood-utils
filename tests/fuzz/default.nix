{ pkgs }:
pkgs.stdenv.mkDerivation {
  pname = "blood-utils-coverage";
  version = "1";
  dontUnpack = true;
  nativeBuildInputs = [ pkgs.pkg-config ];
  buildInputs = [ pkgs.glib ];
  buildPhase = ''
    mkdir -p "$out/bin" "$out/lib"
    $CC -std=c11 -O2 -shared -fPIC -Wall -Wextra -Werror \
      -I${pkgs.qemu-user}/include $(pkg-config --cflags glib-2.0) \
      ${./edges.c} -o "$out/lib/edges.so"
    ln -s ${pkgs.qemu-user}/bin/qemu-x86_64 "$out/bin/"
  '';
  dontInstall = true;
}
