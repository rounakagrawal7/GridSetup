# Third-party notices — GRID Core (Unreal Engine prototype)

GRID Core uses the following third-party assets, downloaded from Fab into this project
and curated to only the assets used by the scene. They are included under their
respective Fab licenses.

## Low Poly Flying Sci Fi Island City

- Author: **Mnostva Art**
- Source: https://www.fab.com/listings/81e34e7d-d23a-43c3-a9e0-b44265a21d3f
- License: Fab Standard License (free — Personal / Professional options)
- Used files: `Content/LP_sci_fi_island/Meshes/Interiors/SM_interiors_island_*` (13 meshes),
  `Content/LP_sci_fi_island/Materials/M_LP_sci_fi_island.uasset`,
  `Content/LP_sci_fi_island/Textures/T_LP_sci_fi_island_512.uasset`.
- Modifications: only a subset of meshes is included; the island and citadel pieces are
  placed and animated procedurally at runtime in `GridCoreEnvironment.cpp`.

## 5 Free Stylized Sci-Fi Skyscrapers

- Author: **Meanopoly**
- Source: https://www.fab.com/listings/484f9c9e-1108-4391-8887-198238cfdd86
- License: Fab Standard License (free — Personal / Professional options)
- Used files: `Content/Free_5_Samples/Static_Meshes/SM_Skyscraper_B1_070.uasset`,
  `Content/Free_5_Samples/Static_Meshes/SM_Skyscraper_B1_082.uasset`,
  `Content/Free_5_Samples/Textures/T_Skyscraper_B1_070_BC.uasset`,
  `T_Skyscraper_B1_070_E.uasset`, `T_Skyscraper_B1_082_BC.uasset`,
  `T_Skyscraper_B1_082_E.uasset`.
- Modifications: mesh material slots are re-assigned to GRID's own `M_GridTower`
  material (`Content/Grid/Materials/`), which uses only the base-colour and emissive
  textures; normal/ORM maps, the original material instances and master material are
  not included.

## GRID avatar GLB

- Source: project-owned rigged GRID character (`art/grid_avatar/grid_avatar_anim.glb`,
  derived from `web/public/models/grid_avatar.glb`).
- `SourceAssets/grid_avatar_single.glb` is the single-mesh/single-rig export prepared in
  Blender for Unreal's Interchange glTF importer.
