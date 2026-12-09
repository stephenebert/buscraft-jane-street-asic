let
  pkgs = import (builtins.fetchTarball "https://github.com/NixOS/nixpkgs/archive/cee01fe2c16da2d972b56c595d96b53fdd8ecc3f.tar.gz") {};
in pkgs.mkShell {
  nativeBuildInputs = [ pkgs.gcc pkgs.cmake pkgs.ninja pkgs.pkg-config ];
  buildInputs = [ pkgs.zlib pkgs.qhull pkgs.libpng pkgs.expat pkgs.curl ];
}
