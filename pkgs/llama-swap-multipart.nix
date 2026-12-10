{ llama-swap }:
assert llama-swap.version == "240";
llama-swap.overrideAttrs (old: {
  patches = (old.patches or [ ]) ++ [ ./llama-swap-multipart.patch ];
})
