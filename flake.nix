{
  description = "Performance engineering lab: exploration Trials, controlled Experiments and Runs, and falsifiable Claims and Witnesses";

  inputs.nixpkgs.url = "github:NixOS/nixpkgs/d9479961b0aad699cf4ab2f6b5b4d8751dabeaea";

  outputs =
    { self, nixpkgs }:
    let
      forAll = nixpkgs.lib.genAttrs [
        "x86_64-linux"
        "aarch64-linux"
        "aarch64-darwin"
      ];
      tools =
        pkgs:
        [
          pkgs.python314
          pkgs.uv
          pkgs.clang
          pkgs.git
        ]
        ++ pkgs.lib.optionals pkgs.stdenv.hostPlatform.isLinux [
          pkgs.perf
          pkgs.systemd
        ];
      env =
        pkgs:
        {
          UV_PYTHON = pkgs.python314.interpreter;
          UV_PYTHON_DOWNLOADS = "never";
          UV_PYTHON_PREFERENCE = "only-system";
        }
        // pkgs.lib.optionalAttrs pkgs.stdenv.hostPlatform.isLinux {
          LD_LIBRARY_PATH = pkgs.lib.makeLibraryPath [
            pkgs.stdenv.cc.cc.lib
            pkgs.zlib
          ];
        };
    in
    {
      devShells = forAll (
        system:
        let
          pkgs = nixpkgs.legacyPackages.${system};
        in
        {
          default = pkgs.mkShell {
            packages = tools pkgs;
            env = env pkgs;
            shellHook = "unset PYTHONPATH";
          };
        }
      );

      packages = forAll (
        system:
        let
          pkgs = nixpkgs.legacyPackages.${system};
          perflab = pkgs.writeShellApplication {
            name = "perflab";
            runtimeInputs = tools pkgs;
            runtimeEnv = env pkgs;
            text = ''
              unset PYTHONPATH
              uv sync --locked --quiet
              exec uv run --locked perflab "$@"
            '';
          };
        in
        {
          inherit perflab;
          default = perflab;
        }
        // nixpkgs.lib.optionalAttrs pkgs.stdenv.hostPlatform.isLinux {
          image = pkgs.dockerTools.buildLayeredImage {
            name = "perflab";
            tag = "latest";
            contents = (tools pkgs) ++ [
              perflab
              pkgs.bashInteractive
              pkgs.coreutils
              pkgs.cacert
            ];
            config = {
              Cmd = [ "bash" ];
              WorkingDir = "/artifact";
              Env = [ "SSL_CERT_FILE=${pkgs.cacert}/etc/ssl/certs/ca-bundle.crt" ];
            };
          };
        }
      );

      apps = forAll (system: {
        perflab = {
          type = "app";
          program = "${self.packages.${system}.perflab}/bin/perflab";
        };
        default = self.apps.${system}.perflab;
      });
    };
}
