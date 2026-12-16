#include "GridCoreEnvironment.h"

#include "Components/DirectionalLightComponent.h"
#include "Components/ExponentialHeightFogComponent.h"
#include "Components/PointLightComponent.h"
#include "Components/SceneComponent.h"
#include "Components/SkyAtmosphereComponent.h"
#include "Components/SkyLightComponent.h"
#include "Components/StaticMeshComponent.h"
#include "Engine/DirectionalLight.h"
#include "Engine/ExponentialHeightFog.h"
#include "Engine/SkyLight.h"
#include "Engine/World.h"
#include "GridCoreVisuals.h"
#include "Materials/MaterialInstanceDynamic.h"
#include "ProceduralMeshComponent.h"

namespace
{
	struct FTerrainPad
	{
		float X;
		float Y;
		float Radius;
		float Blend;
		float Offset;
		bool bAbsolute;
		float AbsoluteHeight;
	};

	float RawTerrainHeight(float X, float Y)
	{
		float H = 0.0f;
		H += 2.4f * FMath::Sin(X * 0.035f + 0.6f) * FMath::Cos(Y * 0.03f - 0.4f);
		H += 1.3f * FMath::Sin(X * 0.08f + Y * 0.06f + 1.3f);
		H += 0.55f * FMath::Sin(X * 0.16f - Y * 0.13f + 0.7f);
		H += 2.0f * FMath::Sin((X * 0.7f + Y * 0.7f) * 0.022f);
		H += 1.4f * FMath::Cos((X * 0.6f - Y * 0.8f) * 0.018f);

		const float R = FMath::Sqrt(X * X + Y * Y);
		const float Angle = FMath::Atan2(Y, X);
		const float Rim = FMath::SmoothStep(235.0f, 420.0f, R);
		const float Ridge = 0.55f + 0.26f * FMath::Sin(Angle * 5.0f + 0.7f) + 0.19f * FMath::Sin(Angle * 11.0f - 1.1f);
		H += Rim * (34.0f + 46.0f * Ridge);
		H += FMath::SmoothStep(390.0f, 560.0f, R) * 85.0f;
		return H;
	}

	const FTerrainPad* TerrainPads(int32& OutCount)
	{
		static const FTerrainPad Pads[] = {
			{ 0.0f, 0.0f, 23.0f, 36.0f, 0.0f, true, 0.0f },
			{ -125.0f, 140.0f, 15.0f, 25.0f, 0.0f, false, 0.0f },
			{ 100.0f, 140.0f, 22.0f, 30.0f, -3.0f, false, 0.0f },
			{ -26.0f, -188.0f, 18.0f, 28.0f, 0.0f, false, 0.0f },
			{ 192.0f, -128.0f, 23.0f, 30.0f, 0.0f, false, 0.0f },
			{ -198.0f, -84.0f, 19.0f, 28.0f, -1.0f, false, 0.0f },
		};
		OutCount = UE_ARRAY_COUNT(Pads);
		return Pads;
	}

	bool NearLandmark(float X, float Y, float Clearance)
	{
		for (const FGridCoreLandmark& Landmark : AGridCoreEnvironment::GetLandmarks())
		{
			const float DX = X - Landmark.Position.X;
			const float DY = Y - Landmark.Position.Y;
			if (DX * DX + DY * DY < Clearance * Clearance)
			{
				return true;
			}
		}
		return false;
	}

	FTransform MakeTransformMeters(const FVector& LocM, const FRotator& Rot, const FVector& Scale)
	{
		return FTransform(Rot, LocM, Scale);
	}
}

AGridCoreEnvironment::AGridCoreEnvironment()
{
	PrimaryActorTick.bCanEverTick = true;
	RootComponent = CreateDefaultSubobject<USceneComponent>(TEXT("Root"));
}

float AGridCoreEnvironment::TerrainHeightMeters(float X, float Y)
{
	float H = RawTerrainHeight(X, Y);
	int32 Count = 0;
	const FTerrainPad* Pads = TerrainPads(Count);
	for (int32 Index = 0; Index < Count; ++Index)
	{
		const FTerrainPad& Pad = Pads[Index];
		const float DX = X - Pad.X;
		const float DY = Y - Pad.Y;
		const float Dist = FMath::Sqrt(DX * DX + DY * DY);
		if (Dist < Pad.Radius + Pad.Blend)
		{
			const float Target = Pad.bAbsolute ? Pad.AbsoluteHeight : (RawTerrainHeight(Pad.X, Pad.Y) + Pad.Offset);
			const float Alpha = 1.0f - FMath::SmoothStep(Pad.Radius, Pad.Radius + Pad.Blend, Dist);
			H = FMath::Lerp(H, Target, Alpha);
		}
	}
	return H;
}

const TArray<FGridCoreLandmark>& AGridCoreEnvironment::GetLandmarks()
{
	static const TArray<FGridCoreLandmark> Items = {
		{ TEXT("GRID CORE"), TEXT("REACTOR DAIS // AVATAR LINK"), FVector2D(0.0f, 0.0f), FLinearColor(0.2f, 1.0f, 0.72f, 1.0f), 34.0f },
		{ TEXT("RELAY RIDGE"), TEXT("UPLINK SPIRE"), FVector2D(-125.0f, 140.0f), FLinearColor(0.25f, 0.78f, 1.0f, 1.0f), 32.0f },
		{ TEXT("CRYSTAL BASIN"), TEXT("LUMEN FIELD"), FVector2D(100.0f, 140.0f), FLinearColor(1.0f, 0.25f, 0.72f, 1.0f), 40.0f },
		{ TEXT("ANCIENT GATE"), TEXT("MONOLITH RING"), FVector2D(-26.0f, -188.0f), FLinearColor(0.68f, 0.38f, 1.0f, 1.0f), 36.0f },
		{ TEXT("FRONTIER OUTPOST"), TEXT("TRADER CAMP"), FVector2D(192.0f, -128.0f), FLinearColor(1.0f, 0.62f, 0.22f, 1.0f), 38.0f },
		{ TEXT("DERELICT WRECK"), TEXT("CRASHED HAULER"), FVector2D(-198.0f, -84.0f), FLinearColor(1.0f, 0.35f, 0.22f, 1.0f), 34.0f },
		{ TEXT("SKYHOLM"), TEXT("FLOATING CITADEL"), FVector2D(128.0f, 210.0f), FLinearColor(0.48f, 0.7f, 1.0f, 1.0f), 38.0f },
	};
	return Items;
}

FString AGridCoreEnvironment::ZoneAt(const FVector2D& PosMeters)
{
	for (const FGridCoreLandmark& Landmark : GetLandmarks())
	{
		if ((PosMeters - Landmark.Position).Size() <= Landmark.Radius)
		{
			return Landmark.Name;
		}
	}
	return TEXT("OPEN FRONTIER");
}

void AGridCoreEnvironment::BeginPlay()
{
	Super::BeginPlay();
	if (!bBuilt)
	{
		BuildWorld();
		bBuilt = true;
	}
}

UStaticMeshComponent* AGridCoreEnvironment::AddShape(
	const TCHAR* Shape,
	UMaterialInterface* Material,
	const FVector& LocationM,
	const FRotator& Rotation,
	const FVector& Scale,
	bool bCastShadow,
	USceneComponent* Parent)
{
	UStaticMeshComponent* Component = GridCoreVisuals::AddShape(
		this,
		Parent ? Parent : RootComponent.Get(),
		Shape,
		Material,
		LocationM,
		Rotation,
		Scale,
		bCastShadow);
	if (Component)
	{
		Shapes.Add(Component);
	}
	return Component;
}

UPointLightComponent* AGridCoreEnvironment::AddLight(
	const FVector& LocationM,
	float Intensity,
	float RadiusM,
	const FLinearColor& Color,
	USceneComponent* Parent)
{
	UPointLightComponent* Light = NewObject<UPointLightComponent>(this);
	Light->SetMobility(EComponentMobility::Movable);
	Light->SetupAttachment(Parent ? Parent : RootComponent.Get());
	Light->SetRelativeLocation(LocationM * 100.0f);
	Light->SetIntensity(Intensity);
	Light->SetAttenuationRadius(RadiusM * 100.0f);
	Light->SetLightColor(Color);
	Light->SetCastShadows(false);
	Light->RegisterComponent();
	Lights.Add(Light);
	return Light;
}

UMaterialInstanceDynamic* AGridCoreEnvironment::MakeGlow(const FLinearColor& Color)
{
	UMaterialInstanceDynamic* MID = GridCoreVisuals::MakeGlow(this, GlowMat, Color);
	if (MID)
	{
		GlowMIDs.Add(MID);
	}
	return MID;
}

UMaterialInstanceDynamic* AGridCoreEnvironment::MakeBeam(const FLinearColor& Color, float Strength, float Opacity)
{
	if (!BeamMat)
	{
		return nullptr;
	}
	UMaterialInstanceDynamic* MID = UMaterialInstanceDynamic::Create(BeamMat, this);
	if (MID)
	{
		MID->SetVectorParameterValue(TEXT("GlowColor"), Color);
		MID->SetScalarParameterValue(TEXT("Strength"), Strength);
		MID->SetScalarParameterValue(TEXT("Opacity"), Opacity);
		GlowMIDs.Add(MID);
	}
	return MID;
}

USceneComponent* AGridCoreEnvironment::MakePivot(
	const FString& Name,
	const FVector& LocationM,
	const FRotator& Rotation,
	USceneComponent* Parent)
{
	USceneComponent* Pivot = NewObject<USceneComponent>(this, *Name);
	Pivot->SetMobility(EComponentMobility::Movable);
	Pivot->SetupAttachment(Parent ? Parent : RootComponent.Get());
	Pivot->SetRelativeLocation(LocationM * 100.0f);
	Pivot->SetRelativeRotation(Rotation);
	Pivot->RegisterComponent();
	return Pivot;
}

void AGridCoreEnvironment::AddRing(
	const FVector& CenterM,
	float RadiusM,
	int32 Segments,
	float Thickness,
	float Height,
	UMaterialInterface* Material,
	USceneComponent* Parent)
{
	if (!Material || Segments < 3)
	{
		return;
	}
	TArray<FTransform> Transforms;
	Transforms.Reserve(Segments);
	const float Step = 2.0f * PI / Segments;
	const float ArcLength = RadiusM * Step * 0.9f;
	for (int32 Index = 0; Index < Segments; ++Index)
	{
		const float Angle = Index * Step;
		const FVector Loc = CenterM + FVector(FMath::Cos(Angle) * RadiusM, FMath::Sin(Angle) * RadiusM, 0.0f);
		const FRotator Rot(0.0f, FMath::RadiansToDegrees(Angle) + 90.0f, 0.0f);
		Transforms.Add(MakeTransformMeters(Loc, Rot, FVector(ArcLength, Thickness, Height)));
	}
	GridCoreVisuals::AddInstancedShapes(this, Parent ? Parent : RootComponent.Get(), TEXT("Cube"), Material, Transforms, false);
}

void AGridCoreEnvironment::AddLightPylon(const FVector& BaseM, float HeightM, UMaterialInterface* GlowMaterial, USceneComponent* Parent)
{
	AddShape(TEXT("Cylinder"), BodyMat, BaseM + FVector(0.0f, 0.0f, HeightM * 0.5f), FRotator::ZeroRotator, FVector(0.34f, 0.34f, HeightM), true, Parent);
	AddShape(TEXT("Cube"), GlowMaterial, BaseM + FVector(0.0f, 0.0f, HeightM), FRotator::ZeroRotator, FVector(0.55f, 0.55f, 0.16f), false, Parent);
	AddShape(TEXT("Sphere"), GlowMaterial, BaseM + FVector(0.0f, 0.0f, HeightM + 0.28f), FRotator::ZeroRotator, FVector(0.42f), false, Parent);
}

void AGridCoreEnvironment::BuildWorld()
{
	FloorMat = GridCoreVisuals::GridMaterial(TEXT("M_GridFloor"));
	WallMat = GridCoreVisuals::GridMaterial(TEXT("M_GridWall"));
	BodyMat = GridCoreVisuals::GridMaterial(TEXT("M_GridBody"));
	GlowMat = GridCoreVisuals::GridMaterial(TEXT("M_GridGlow"));
	LineMat = GridCoreVisuals::GridMaterial(TEXT("M_GridLine"));
	TerrainMat = GridCoreVisuals::GridMaterial(TEXT("M_GridTerrain"));
	BeamMat = GridCoreVisuals::GridMaterial(TEXT("M_GridBeam"));
	PlanetMat = GridCoreVisuals::GridMaterial(TEXT("M_GridPlanet"));
	RockMat = GridCoreVisuals::GridMaterial(TEXT("M_GridRock"));
	CrystalMat = GridCoreVisuals::GridMaterial(TEXT("M_GridCrystal"));

	CyanGlow = MakeGlow(FLinearColor(0.06f, 0.85f, 1.2f));
	GreenGlow = MakeGlow(FLinearColor(0.08f, 1.1f, 0.6f));
	MagentaGlow = MakeGlow(FLinearColor(1.1f, 0.14f, 0.78f));
	VioletGlow = MakeGlow(FLinearColor(0.58f, 0.24f, 1.25f));
	AmberGlow = MakeGlow(FLinearColor(1.2f, 0.58f, 0.14f));
	RedGlow = MakeGlow(FLinearColor(1.3f, 0.12f, 0.16f));
	WhiteGlow = MakeGlow(FLinearColor(0.85f, 1.1f, 1.25f));

	CrystalMagenta = GridCoreVisuals::MakeGlow(this, CrystalMat, FLinearColor(1.15f, 0.12f, 0.8f));
	CrystalViolet = GridCoreVisuals::MakeGlow(this, CrystalMat, FLinearColor(0.6f, 0.26f, 1.4f));
	CrystalCyan = GridCoreVisuals::MakeGlow(this, CrystalMat, FLinearColor(0.08f, 0.9f, 1.25f));
	if (CrystalMagenta) { GlowMIDs.Add(CrystalMagenta); }
	if (CrystalViolet) { GlowMIDs.Add(CrystalViolet); }
	if (CrystalCyan) { GlowMIDs.Add(CrystalCyan); }

	BuildSkyAndLighting();
	BuildTerrain();
	BuildCoreSite();
	BuildRelayRidge();
	BuildCrystalBasin();
	BuildAncientGate();
	BuildOutpost();
	BuildWreck();
	BuildFloatingCity();
	BuildHorizon();
	BuildRoutes();
	BuildScatter();
	BuildDrones();
	SetCoreMood(CoreMood);
}

void AGridCoreEnvironment::BuildSkyAndLighting()
{
	UWorld* World = GetWorld();
	if (!World)
	{
		return;
	}
	FActorSpawnParameters SpawnParams;
	SpawnParams.SpawnCollisionHandlingOverride = ESpawnActorCollisionHandlingMethod::AlwaysSpawn;

	if (ASkyAtmosphere* Atmosphere = World->SpawnActor<ASkyAtmosphere>(FVector::ZeroVector, FRotator::ZeroRotator, SpawnParams))
	{
		if (USkyAtmosphereComponent* Comp = Atmosphere->GetComponent())
		{
			Comp->SetMobility(EComponentMobility::Movable);
		}
	}

	if (ADirectionalLight* Sun = World->SpawnActor<ADirectionalLight>(FVector(0.0f, 0.0f, 10000.0f), FRotator(-8.0f, 35.0f, 0.0f), SpawnParams))
	{
		Sun->SetActorRotation(FRotator(-8.0f, 35.0f, 0.0f));
		if (UDirectionalLightComponent* Light = Cast<UDirectionalLightComponent>(Sun->GetComponent()))
		{
			Light->SetMobility(EComponentMobility::Movable);
			Light->SetIntensity(8.0f);
			Light->SetLightColor(FLinearColor(1.0f, 0.74f, 0.52f));
			Light->SetAtmosphereSunLight(true);
			Light->SetCastShadows(true);
		}
	}

	if (ASkyLight* Sky = World->SpawnActor<ASkyLight>(FVector(0.0f, 0.0f, 2000.0f), FRotator::ZeroRotator, SpawnParams))
	{
		if (USkyLightComponent* SkyComp = Sky->GetLightComponent())
		{
			SkyComp->SetMobility(EComponentMobility::Movable);
			SkyComp->SetIntensity(1.0f);
			SkyComp->SetRealTimeCapture(false);
			SkyComp->bLowerHemisphereIsBlack = false;
			SkyComp->RecaptureSky();
		}
	}

	if (AExponentialHeightFog* Fog = World->SpawnActor<AExponentialHeightFog>(FVector(0.0f, 0.0f, -300.0f), FRotator::ZeroRotator, SpawnParams))
	{
		if (UExponentialHeightFogComponent* FogComp = Fog->GetComponent())
		{
			FogComp->SetMobility(EComponentMobility::Movable);
			FogComp->SetFogDensity(0.012f);
			FogComp->SetFogHeightFalloff(0.10f);
			FogComp->SetFogInscatteringColor(FLinearColor(0.03f, 0.075f, 0.115f));
			FogComp->SetFogMaxOpacity(0.7f);
			FogComp->SetStartDistance(3500.0f);
			FogComp->SetDirectionalInscatteringExponent(7.0f);
			FogComp->SetDirectionalInscatteringColor(FLinearColor(0.55f, 0.22f, 0.1f));
			FogComp->SetFogCutoffDistance(1500000.0f);
		}
	}

	// Banded gas giant + pale moon far in the sky (unlit, beyond the fog cutoff).
	if (PlanetMat)
	{
		UMaterialInstanceDynamic* GiantMID = UMaterialInstanceDynamic::Create(PlanetMat, this);
		if (GiantMID)
		{
			GiantMID->SetVectorParameterValue(TEXT("ColorA"), FLinearColor(0.015f, 0.032f, 0.085f));
			GiantMID->SetVectorParameterValue(TEXT("ColorB"), FLinearColor(0.045f, 0.19f, 0.26f));
			GiantMID->SetScalarParameterValue(TEXT("Brightness"), 5.2f);
			GlowMIDs.Add(GiantMID);
		}
		const FVector GiantDir = FVector(0.53f, 0.81f, 0.24f).GetSafeNormal();
		UMaterialInterface* GiantMat = GiantMID;
		if (!GiantMat)
		{
			GiantMat = PlanetMat;
		}
		AddShape(TEXT("Sphere"), GiantMat, GiantDir * 26000.0f, FRotator(0.0f, 25.0f, 18.0f), FVector(6200.0f), false);

		UMaterialInstanceDynamic* MoonMID = UMaterialInstanceDynamic::Create(PlanetMat, this);
		if (MoonMID)
		{
			MoonMID->SetVectorParameterValue(TEXT("ColorA"), FLinearColor(0.46f, 0.50f, 0.58f));
			MoonMID->SetVectorParameterValue(TEXT("ColorB"), FLinearColor(0.58f, 0.64f, 0.73f));
			MoonMID->SetScalarParameterValue(TEXT("Brightness"), 3.2f);
			GlowMIDs.Add(MoonMID);
		}
		const FVector MoonDir = FVector(-0.36f, 0.90f, 0.26f).GetSafeNormal();
		UMaterialInterface* MoonMat = MoonMID;
		if (!MoonMat)
		{
			MoonMat = PlanetMat;
		}
		AddShape(TEXT("Sphere"), MoonMat, MoonDir * 23000.0f, FRotator(0.0f, 0.0f, 0.0f), FVector(1250.0f), false);
	}
}

void AGridCoreEnvironment::BuildTerrain()
{
	const float HalfSize = 450.0f;
	const int32 Cells = 200;
	const float Step = (HalfSize * 2.0f) / Cells;
	const int32 Side = Cells + 1;

	TArray<FVector> Vertices;
	TArray<int32> Triangles;
	TArray<FVector> Normals;
	TArray<FVector2D> UVs;
	TArray<FLinearColor> Colors;
	Vertices.Reserve(Side * Side);
	Normals.Reserve(Side * Side);
	UVs.Reserve(Side * Side);
	Colors.Reserve(Side * Side);
	Triangles.Reserve(Cells * Cells * 6);

	auto TerrainColor = [](float X, float Y, float H) -> FLinearColor
	{
		const float N1 = FMath::PerlinNoise2D(FVector2D(X * 0.018f + 3.1f, Y * 0.018f - 2.2f));
		const float N2 = FMath::PerlinNoise2D(FVector2D(X * 0.055f - 9.0f, Y * 0.055f + 4.0f));
		const float N3 = FMath::PerlinNoise2D(FVector2D(X * 0.004f + 1.7f, Y * 0.004f - 5.3f));

		const FLinearColor Base(0.075f, 0.10f, 0.125f);
		const FLinearColor Dust(0.20f, 0.15f, 0.115f);
		const FLinearColor Moss(0.04f, 0.17f, 0.13f);
		const FLinearColor Rock(0.15f, 0.16f, 0.23f);

		FLinearColor Col = FMath::Lerp(Base, Dust, FMath::Clamp(0.5f + N1 * 0.9f, 0.0f, 1.0f) * 0.7f);
		Col = FMath::Lerp(Col, Moss, FMath::Clamp(0.5f + N2 * 1.1f, 0.0f, 1.0f) * 0.5f);
		const float Alt = FMath::Clamp((H - 6.0f) / 55.0f, 0.0f, 1.0f);
		Col = FMath::Lerp(Col, Rock, Alt * 0.8f);

		const float BasinDist = (FVector2D(X, Y) - FVector2D(100.0f, 140.0f)).Size();
		if (BasinDist < 54.0f)
		{
			const float T = (1.0f - FMath::SmoothStep(20.0f, 54.0f, BasinDist)) * 0.55f;
			Col = FMath::Lerp(Col, FLinearColor(0.16f, 0.055f, 0.18f), T);
		}
		const float CoreDist = FMath::Sqrt(X * X + Y * Y);
		if (CoreDist < 48.0f)
		{
			Col = FMath::Lerp(Col, FLinearColor(0.045f, 0.07f, 0.08f), 1.0f - FMath::SmoothStep(22.0f, 48.0f, CoreDist));
		}
		const float Variation = 1.0f + N3 * 0.25f;
		return FLinearColor(
			FMath::Clamp(Col.R * Variation, 0.0f, 1.0f),
			FMath::Clamp(Col.G * Variation, 0.0f, 1.0f),
			FMath::Clamp(Col.B * Variation, 0.0f, 1.0f),
			1.0f);
	};

	for (int32 IY = 0; IY <= Cells; ++IY)
	{
		for (int32 IX = 0; IX <= Cells; ++IX)
		{
			const float X = -HalfSize + IX * Step;
			const float Y = -HalfSize + IY * Step;
			const float H = TerrainHeightMeters(X, Y);
			Vertices.Add(FVector(X * 100.0f, Y * 100.0f, H * 100.0f));

			const float D = 2.0f;
			const float Hx1 = TerrainHeightMeters(X + D, Y);
			const float Hx0 = TerrainHeightMeters(X - D, Y);
			const float Hy1 = TerrainHeightMeters(X, Y + D);
			const float Hy0 = TerrainHeightMeters(X, Y - D);
			Normals.Add(FVector(-(Hx1 - Hx0) / (2.0f * D), -(Hy1 - Hy0) / (2.0f * D), 1.0f).GetSafeNormal());
			UVs.Add(FVector2D((X + HalfSize) / (2.0f * HalfSize) * 16.0f, (Y + HalfSize) / (2.0f * HalfSize) * 16.0f));
			Colors.Add(TerrainColor(X, Y, H));
		}
	}

	for (int32 IY = 0; IY < Cells; ++IY)
	{
		for (int32 IX = 0; IX < Cells; ++IX)
		{
			const int32 A = IY * Side + IX;
			const int32 B = (IY + 1) * Side + IX;
			const int32 C = IY * Side + IX + 1;
			const int32 D = (IY + 1) * Side + IX + 1;
			Triangles.Add(A);
			Triangles.Add(B);
			Triangles.Add(C);
			Triangles.Add(B);
			Triangles.Add(D);
			Triangles.Add(C);
		}
	}

	Terrain = NewObject<UProceduralMeshComponent>(this, TEXT("Terrain"));
	Terrain->SetMobility(EComponentMobility::Movable);
	Terrain->SetupAttachment(RootComponent);
	Terrain->RegisterComponent();
	TArray<FProcMeshTangent> Tangents;
	Terrain->CreateMeshSection_LinearColor(0, Vertices, Triangles, Normals, UVs, Colors, Tangents, false, false);
	Terrain->SetMaterial(0, TerrainMat);
	Terrain->SetCastShadow(true);
	Terrain->SetCollisionEnabled(ECollisionEnabled::NoCollision);
}

void AGridCoreEnvironment::BuildCoreSite()
{
	// Stepped landing platform.
	AddShape(TEXT("Cylinder"), BodyMat, FVector(0.0f, 0.0f, 0.22f), FRotator::ZeroRotator, FVector(38.0f, 38.0f, 0.44f), true);
	AddShape(TEXT("Cylinder"), WallMat, FVector(0.0f, 0.0f, 0.50f), FRotator::ZeroRotator, FVector(32.0f, 32.0f, 0.14f), true);
	AddShape(TEXT("Cylinder"), FloorMat, FVector(0.0f, 0.0f, 0.595f), FRotator::ZeroRotator, FVector(29.0f, 29.0f, 0.05f), false);

	AddRing(FVector(0.0f, 0.0f, 0.635f), 13.9f, 84, 0.13f, 0.04f, CyanGlow, nullptr);
	AddRing(FVector(0.0f, 0.0f, 0.635f), 10.6f, 64, 0.08f, 0.04f, GreenGlow, nullptr);
	AddRing(FVector(0.0f, 0.0f, 0.635f), 7.4f, 48, 0.07f, 0.04f, CyanGlow, nullptr);

	for (int32 Index = 0; Index < 8; ++Index)
	{
		const float Angle = (Index * 45.0f + 22.5f) * PI / 180.0f;
		const FVector Loc(FMath::Cos(Angle) * 10.9f, FMath::Sin(Angle) * 10.9f, 0.63f);
		AddShape(TEXT("Cube"), (Index % 2 == 0) ? CyanGlow.Get() : GreenGlow.Get(), Loc, FRotator(0.0f, FMath::RadiansToDegrees(Angle), 0.0f), FVector(5.2f, 0.07f, 0.03f), false);
	}

	// Central dais (avatar stands at world Z = 1.18m).
	AddShape(TEXT("Cylinder"), BodyMat, FVector(0.0f, 0.0f, 0.88f), FRotator::ZeroRotator, FVector(9.0f, 9.0f, 0.52f), true);
	AddShape(TEXT("Cylinder"), FloorMat, FVector(0.0f, 0.0f, 1.15f), FRotator::ZeroRotator, FVector(8.0f, 8.0f, 0.04f), false);
	CoreMoodRingMID = MakeGlow(FLinearColor(0.08f, 0.9f, 1.3f));
	AddRing(FVector(0.0f, 0.0f, 1.19f), 3.82f, 40, 0.14f, 0.05f, CoreMoodRingMID, nullptr);
	AddRing(FVector(0.0f, 0.0f, 1.02f), 4.62f, 44, 0.1f, 0.08f, GreenGlow, nullptr);

	// Four light pylons on the platform rim.
	const FVector2D PylonPositions[] = {
		FVector2D(-12.6f, 8.6f),
		FVector2D(12.6f, 8.6f),
		FVector2D(-12.6f, -8.4f),
		FVector2D(12.6f, -8.4f),
	};
	for (int32 Index = 0; Index < 4; ++Index)
	{
		AddLightPylon(FVector(PylonPositions[Index].X, PylonPositions[Index].Y, 0.60f), 5.4f, (Index % 2 == 0) ? GreenGlow.Get() : CyanGlow.Get());
	}

	// Grand backdrop arch behind the avatar.
	AddShape(TEXT("Cube"), BodyMat, FVector(-9.6f, 8.6f, 6.2f), FRotator::ZeroRotator, FVector(1.7f, 1.9f, 12.4f), true);
	AddShape(TEXT("Cube"), BodyMat, FVector(9.6f, 8.6f, 6.2f), FRotator::ZeroRotator, FVector(1.7f, 1.9f, 12.4f), true);
	AddShape(TEXT("Cube"), BodyMat, FVector(0.0f, 8.6f, 12.8f), FRotator::ZeroRotator, FVector(20.9f, 2.1f, 1.4f), true);
	AddShape(TEXT("Cube"), WallMat, FVector(-11.7f, 8.6f, 2.4f), FRotator(0.0f, 0.0f, -18.0f), FVector(1.0f, 2.4f, 5.2f), true);
	AddShape(TEXT("Cube"), WallMat, FVector(11.7f, 8.6f, 2.4f), FRotator(0.0f, 0.0f, 18.0f), FVector(1.0f, 2.4f, 5.2f), true);

	AddShape(TEXT("Cube"), CyanGlow, FVector(-9.6f, 7.62f, 6.0f), FRotator::ZeroRotator, FVector(0.16f, 0.07f, 9.4f), false);
	AddShape(TEXT("Cube"), GreenGlow, FVector(9.6f, 7.62f, 6.0f), FRotator::ZeroRotator, FVector(0.16f, 0.07f, 9.4f), false);
	AddShape(TEXT("Cube"), CyanGlow, FVector(0.0f, 7.52f, 12.15f), FRotator::ZeroRotator, FVector(16.8f, 0.08f, 0.16f), false);
	AddShape(TEXT("Cube"), GreenGlow, FVector(0.0f, 7.50f, 11.82f), FRotator::ZeroRotator, FVector(12.8f, 0.06f, 0.08f), false);

	// Rotating mood sigil inside the arch (ring in XZ plane, facing the camera).
	CoreSigilPivot = MakePivot(TEXT("CoreSigilPivot"), FVector(0.0f, 7.35f, 9.5f), FRotator::ZeroRotator);
	CoreMoodSigilMID = MakeGlow(FLinearColor(0.08f, 1.0f, 1.45f));
	{
		TArray<FTransform> SigilTransforms;
		for (int32 Index = 0; Index < 30; ++Index)
		{
			const float A = (static_cast<float>(Index) / 30.0f) * 2.0f * PI;
			const float Jitter = (Index % 5 == 0) ? 0.42f : 0.24f;
			SigilTransforms.Add(MakeTransformMeters(
				FVector(FMath::Cos(A) * 2.85f, 0.0f, FMath::Sin(A) * 2.85f),
				FRotator::ZeroRotator,
				FVector(Jitter)));
		}
		GridCoreVisuals::AddInstancedShapes(this, CoreSigilPivot, TEXT("Sphere"), CoreMoodSigilMID, SigilTransforms, false);
	}

	// Beacon light column rising just behind the dais (backlight for the avatar).
	CoreMoodBeamMID = MakeBeam(FLinearColor(0.08f, 0.75f, 1.1f), 1.4f, 0.07f);
	AddShape(TEXT("Cylinder"), CoreMoodBeamMID, FVector(0.0f, 2.6f, 31.0f), FRotator::ZeroRotator, FVector(0.62f, 0.62f, 60.0f), false);
	UMaterialInstanceDynamic* OuterBeam = MakeBeam(FLinearColor(0.07f, 0.45f, 0.85f), 0.7f, 0.028f);
	AddShape(TEXT("Cylinder"), OuterBeam, FVector(0.0f, 2.6f, 28.5f), FRotator::ZeroRotator, FVector(1.9f, 1.9f, 55.0f), false);

	// Slowly counter-rotating energy rings around the avatar.
	CoreRingPivotA = MakePivot(TEXT("CoreRingPivotA"), FVector(0.0f, 0.0f, 2.35f), FRotator(10.0f, 0.0f, 6.0f));
	AddRing(FVector::ZeroVector, 3.35f, 48, 0.085f, 0.085f, CoreMoodRingMID, CoreRingPivotA);
	CoreRingPivotB = MakePivot(TEXT("CoreRingPivotB"), FVector(0.0f, 0.0f, 1.7f), FRotator(-22.0f, 0.0f, 36.0f));
	AddRing(FVector::ZeroVector, 4.05f, 56, 0.075f, 0.075f, GreenGlow, CoreRingPivotB);

	CorePulseLight = AddLight(FVector(0.0f, 0.0f, 3.4f), 1800.0f, 30.0f, FLinearColor(0.35f, 0.9f, 1.0f));
	AddLight(FVector(-11.5f, -7.5f, 4.4f), 900.0f, 22.0f, FLinearColor(0.3f, 1.0f, 0.8f));
	AddLight(FVector(11.5f, -7.5f, 4.4f), 850.0f, 22.0f, FLinearColor(0.35f, 0.65f, 1.0f));
	AddLight(FVector(0.0f, 6.2f, 9.8f), 1200.0f, 22.0f, FLinearColor(0.3f, 0.85f, 1.0f));
}

void AGridCoreEnvironment::BuildRelayRidge()
{
	const FVector2D Pos(-125.0f, 140.0f);
	const float H = TerrainHeightMeters(Pos.X, Pos.Y);
	USceneComponent* Pivot = MakePivot(TEXT("RelayPivot"), FVector(Pos.X, Pos.Y, H));

	AddShape(TEXT("Cylinder"), BodyMat, FVector(0.0f, 0.0f, 0.15f), FRotator::ZeroRotator, FVector(18.0f, 18.0f, 0.3f), true, Pivot);
	AddShape(TEXT("Cylinder"), FloorMat, FVector(0.0f, 0.0f, 0.32f), FRotator::ZeroRotator, FVector(15.0f, 15.0f, 0.06f), false, Pivot);
	AddRing(FVector(0.0f, 0.0f, 0.37f), 8.2f, 48, 0.14f, 0.05f, CyanGlow, Pivot);
	AddRing(FVector(0.0f, 0.0f, 0.37f), 4.6f, 32, 0.1f, 0.05f, GreenGlow, Pivot);

	// Tapered uplink mast.
	AddShape(TEXT("Cylinder"), BodyMat, FVector(0.0f, 0.0f, 2.4f), FRotator::ZeroRotator, FVector(4.2f, 4.2f, 4.8f), true, Pivot);
	AddShape(TEXT("Cylinder"), WallMat, FVector(0.0f, 0.0f, 8.5f), FRotator::ZeroRotator, FVector(2.9f, 2.9f, 7.6f), true, Pivot);
	AddShape(TEXT("Cylinder"), BodyMat, FVector(0.0f, 0.0f, 17.2f), FRotator::ZeroRotator, FVector(1.9f, 1.9f, 10.0f), true, Pivot);
	AddShape(TEXT("Cylinder"), WallMat, FVector(0.0f, 0.0f, 28.5f), FRotator::ZeroRotator, FVector(1.1f, 1.1f, 12.0f), true, Pivot);
	AddShape(TEXT("Cylinder"), BodyMat, FVector(0.0f, 0.0f, 38.0f), FRotator::ZeroRotator, FVector(0.55f, 0.55f, 7.0f), true, Pivot);
	AddShape(TEXT("Cylinder"), WallMat, FVector(0.0f, 0.0f, 44.5f), FRotator::ZeroRotator, FVector(0.18f, 0.18f, 5.0f), false, Pivot);

	// Struts.
	AddShape(TEXT("Cube"), BodyMat, FVector(-2.4f, 0.0f, 1.9f), FRotator(0.0f, 0.0f, -22.0f), FVector(0.5f, 0.5f, 5.4f), true, Pivot);
	AddShape(TEXT("Cube"), BodyMat, FVector(2.4f, 0.0f, 1.9f), FRotator(0.0f, 0.0f, 22.0f), FVector(0.5f, 0.5f, 5.4f), true, Pivot);
	AddShape(TEXT("Cube"), BodyMat, FVector(0.0f, -2.4f, 1.9f), FRotator(22.0f, 0.0f, 0.0f), FVector(0.5f, 0.5f, 5.4f), true, Pivot);
	AddShape(TEXT("Cube"), BodyMat, FVector(0.0f, 2.4f, 1.9f), FRotator(-22.0f, 0.0f, 0.0f), FVector(0.5f, 0.5f, 5.4f), true, Pivot);

	// Rotating scanner ring + static bands.
	RelayRingPivot = MakePivot(TEXT("RelayRingPivot"), FVector(0.0f, 0.0f, 18.0f), FRotator::ZeroRotator, Pivot);
	AddRing(FVector::ZeroVector, 3.8f, 36, 0.14f, 0.12f, CyanGlow, RelayRingPivot);
	AddRing(FVector(0.0f, 0.0f, 11.0f), 3.1f, 30, 0.11f, 0.1f, GreenGlow, Pivot);
	AddRing(FVector(0.0f, 0.0f, 27.5f), 2.4f, 28, 0.1f, 0.1f, AmberGlow, Pivot);

	// Dishes and sensor pods.
	AddShape(TEXT("Cylinder"), WallMat, FVector(-2.5f, 1.7f, 13.6f), FRotator(0.0f, 35.0f, 58.0f), FVector(2.8f, 2.8f, 0.36f), true, Pivot);
	AddShape(TEXT("Sphere"), CyanGlow, FVector(-2.9f, 2.0f, 14.1f), FRotator::ZeroRotator, FVector(0.36f), false, Pivot);
	AddShape(TEXT("Cylinder"), WallMat, FVector(2.2f, -2.0f, 23.4f), FRotator(0.0f, -40.0f, -56.0f), FVector(2.2f, 2.2f, 0.3f), true, Pivot);
	AddShape(TEXT("Sphere"), GreenGlow, FVector(2.5f, -2.3f, 23.9f), FRotator::ZeroRotator, FVector(0.3f), false, Pivot);

	// Equipment shack, crates and power cells.
	AddShape(TEXT("Cube"), BodyMat, FVector(5.9f, 3.0f, 1.75f), FRotator(0.0f, 12.0f, 0.0f), FVector(4.4f, 3.5f, 3.2f), true, Pivot);
	AddShape(TEXT("Cube"), WallMat, FVector(5.9f, 3.0f, 3.55f), FRotator(0.0f, 12.0f, 0.0f), FVector(5.0f, 4.1f, 0.32f), true, Pivot);
	AddShape(TEXT("Cube"), AmberGlow, FVector(3.85f, 1.35f, 2.1f), FRotator(0.0f, 12.0f, 0.0f), FVector(0.09f, 1.3f, 0.32f), false, Pivot);
	AddShape(TEXT("Cube"), CyanGlow, FVector(7.1f, 4.2f, 2.7f), FRotator(0.0f, 12.0f, 0.0f), FVector(1.6f, 0.08f, 0.24f), false, Pivot);
	AddShape(TEXT("Cube"), WallMat, FVector(-5.4f, -3.2f, 1.15f), FRotator(0.0f, 28.0f, 0.0f), FVector(2.4f, 1.8f, 2.0f), true, Pivot);
	AddShape(TEXT("Cube"), BodyMat, FVector(-4.2f, -5.0f, 0.95f), FRotator(0.0f, -12.0f, 0.0f), FVector(1.9f, 1.5f, 1.6f), true, Pivot);
	AddShape(TEXT("Cube"), AmberGlow, FVector(-4.2f, -5.78f, 1.35f), FRotator(0.0f, -12.0f, 0.0f), FVector(1.2f, 0.05f, 0.08f), false, Pivot);

	// Beacon.
	AddShape(TEXT("Sphere"), AmberGlow, FVector(0.0f, 0.0f, 47.2f), FRotator::ZeroRotator, FVector(1.5f), false, Pivot);
	RelayBeaconLight = AddLight(FVector(0.0f, 0.0f, 47.0f), 2200.0f, 55.0f, FLinearColor(1.0f, 0.6f, 0.2f), Pivot);

	AddLight(FVector(-4.2f, -4.8f, 4.4f), 1200.0f, 24.0f, FLinearColor(0.35f, 0.75f, 1.0f), Pivot);
	AddLight(FVector(4.4f, 4.4f, 4.4f), 1000.0f, 22.0f, FLinearColor(0.3f, 1.0f, 0.75f), Pivot);
	AddLight(FVector(0.0f, 0.0f, 18.0f), 1400.0f, 28.0f, FLinearColor(0.35f, 0.8f, 1.0f), Pivot);
}

void AGridCoreEnvironment::BuildCrystalBasin()
{
	const FVector2D Pos(100.0f, 140.0f);
	const float H = TerrainHeightMeters(Pos.X, Pos.Y);
	USceneComponent* Pivot = MakePivot(TEXT("CrystalPivot"), FVector(Pos.X, Pos.Y, H));

	// Bioluminescent pool and rim.
	UMaterialInstanceDynamic* PoolMID = MakeGlow(FLinearColor(0.02f, 0.32f, 0.4f));
	AddShape(TEXT("Cylinder"), PoolMID, FVector(0.0f, 0.0f, 0.05f), FRotator::ZeroRotator, FVector(24.0f, 24.0f, 0.08f), false, Pivot);
	UMaterialInstanceDynamic* PoolCoreMID = MakeGlow(FLinearColor(0.05f, 0.7f, 0.85f));
	AddShape(TEXT("Cylinder"), PoolCoreMID, FVector(0.0f, 0.0f, 0.095f), FRotator::ZeroRotator, FVector(12.0f, 12.0f, 0.03f), false, Pivot);
	AddRing(FVector(0.0f, 0.0f, 0.12f), 12.4f, 56, 0.2f, 0.05f, CyanGlow, Pivot);

	{
		TArray<FTransform> RimRocks;
		FRandomStream Stream(77);
		for (int32 Index = 0; Index < 30; ++Index)
		{
			const float Angle = Stream.FRandRange(0.0f, 2.0f * PI);
			const float Radius = Stream.FRandRange(12.4f, 15.0f);
			const FVector Loc(FMath::Cos(Angle) * Radius, FMath::Sin(Angle) * Radius, Stream.FRandRange(0.2f, 0.7f));
			const FVector Scale(Stream.FRandRange(1.3f, 2.8f), Stream.FRandRange(1.1f, 2.4f), Stream.FRandRange(0.8f, 1.7f));
			RimRocks.Add(MakeTransformMeters(Loc, FRotator(Stream.FRandRange(-15.0f, 15.0f), Stream.FRandRange(0.0f, 360.0f), Stream.FRandRange(-15.0f, 15.0f)), Scale));
		}
		GridCoreVisuals::AddInstancedShapes(this, Pivot, TEXT("Sphere"), RockMat, RimRocks, true);
	}

	struct FClusterSpec
	{
		float X;
		float Y;
		int32 ColorIndex;
		float Scale;
	};
	const FClusterSpec Clusters[] = {
		{ -14.5f, 5.0f, 0, 1.25f },
		{ 12.5f, 10.5f, 1, 1.15f },
		{ 15.0f, -9.0f, 2, 1.05f },
		{ -10.5f, -13.5f, 0, 1.0f },
		{ -3.5f, 17.5f, 1, 1.2f },
		{ 20.0f, -1.5f, 2, 0.9f },
		{ -20.0f, -4.5f, 0, 0.85f },
		{ 2.0f, -19.5f, 2, 0.95f },
	};

	FRandomStream Stream(4242);
	for (int32 ClusterIndex = 0; ClusterIndex < UE_ARRAY_COUNT(Clusters); ++ClusterIndex)
	{
		const FClusterSpec& Spec = Clusters[ClusterIndex];
		UMaterialInstanceDynamic* Mat = (Spec.ColorIndex == 0) ? CrystalMagenta.Get() : ((Spec.ColorIndex == 1) ? CrystalViolet.Get() : CrystalCyan.Get());
		const int32 Shards = 4 + (ClusterIndex % 3);
		for (int32 Shard = 0; Shard < Shards; ++Shard)
		{
			const float Angle = Stream.FRandRange(0.0f, 2.0f * PI);
			const float Dist = (Shard == 0) ? 0.0f : Stream.FRandRange(0.8f, 2.6f);
			const float Height = ((Shard == 0) ? Stream.FRandRange(8.0f, 13.0f) : Stream.FRandRange(3.0f, 7.5f)) * Spec.Scale;
			const float Radius = ((Shard == 0) ? Stream.FRandRange(1.4f, 2.0f) : Stream.FRandRange(0.8f, 1.4f)) * Spec.Scale;
			const float LX = Spec.X + FMath::Cos(Angle) * Dist;
			const float LY = Spec.Y + FMath::Sin(Angle) * Dist;
			const float LocalGround = TerrainHeightMeters(Pos.X + LX, Pos.Y + LY) - H;
			const FVector Loc(LX, LY, LocalGround + Height * 0.46f);
			const FRotator Rot(Stream.FRandRange(-15.0f, 15.0f), Stream.FRandRange(0.0f, 360.0f), Stream.FRandRange(-15.0f, 15.0f));
			AddShape(TEXT("Cone"), Mat, Loc, Rot, FVector(Radius, Radius, Height), false, Pivot);
		}
		const FLinearColor LightColor = (Spec.ColorIndex == 0) ? FLinearColor(1.0f, 0.25f, 0.75f) : ((Spec.ColorIndex == 1) ? FLinearColor(0.6f, 0.35f, 1.0f) : FLinearColor(0.25f, 0.85f, 1.0f));
		AddLight(FVector(Spec.X, Spec.Y, 4.8f), 1900.0f, 30.0f, LightColor, Pivot);
	}

	// Instanced small crystal fields in three colors.
	TArray<FTransform> ShardBins[3];
	FRandomStream ShardStream(9001);
	for (int32 Index = 0; Index < 170; ++Index)
	{
		float LX = 0.0f;
		float LY = 0.0f;
		bool bInsideBasin = Index < 105;
		if (bInsideBasin)
		{
			const float Angle = ShardStream.FRandRange(0.0f, 2.0f * PI);
			const float Radius = ShardStream.FRandRange(15.5f, 55.0f);
			LX = FMath::Cos(Angle) * Radius;
			LY = FMath::Sin(Angle) * Radius;
		}
		else
		{
			for (int32 Attempt = 0; Attempt < 12; ++Attempt)
			{
				const float WX = ShardStream.FRandRange(-330.0f, 330.0f);
				const float WY = ShardStream.FRandRange(-330.0f, 330.0f);
				if (WX * WX + WY * WY > 330.0f * 330.0f || NearLandmark(WX, WY, 20.0f))
				{
					continue;
				}
				LX = WX - Pos.X;
				LY = WY - Pos.Y;
				break;
			}
		}
		const float WX = Pos.X + LX;
		const float WY = Pos.Y + LY;
		if (WX * WX + WY * WY > 338.0f * 338.0f || NearLandmark(WX, WY, 12.0f))
		{
			continue;
		}
		const float LocalGround = TerrainHeightMeters(WX, WY) - H;
		const float Width = ShardStream.FRandRange(0.45f, 1.35f);
		const float Height = ShardStream.FRandRange(1.3f, 5.2f);
		const FVector Loc(LX, LY, LocalGround + Height * 0.44f);
		const FRotator Rot(ShardStream.FRandRange(-16.0f, 16.0f), ShardStream.FRandRange(0.0f, 360.0f), ShardStream.FRandRange(-16.0f, 16.0f));
		ShardBins[Index % 3].Add(MakeTransformMeters(Loc, Rot, FVector(Width, Width, Height)));
	}
	GridCoreVisuals::AddInstancedShapes(this, Pivot, TEXT("Cone"), CrystalMagenta, ShardBins[0], false);
	GridCoreVisuals::AddInstancedShapes(this, Pivot, TEXT("Cone"), CrystalViolet, ShardBins[1], false);
	GridCoreVisuals::AddInstancedShapes(this, Pivot, TEXT("Cone"), CrystalCyan, ShardBins[2], false);

	// Floating motes of light above the basin.
	for (int32 Index = 0; Index < 6; ++Index)
	{
		UMaterialInstanceDynamic* Mat = (Index % 3 == 0) ? CrystalMagenta.Get() : ((Index % 3 == 1) ? CrystalCyan.Get() : CrystalViolet.Get());
		UStaticMeshComponent* Orb = GridCoreVisuals::AddShape(
			this, Pivot, TEXT("Sphere"), Mat, FVector(6.0f + Index * 2.0f, 0.0f, 4.0f + Index), FRotator::ZeroRotator, FVector(0.36f), false);
		if (Orb)
		{
			CrystalOrbs.Add(Orb);
			Shapes.Add(Orb);
		}
	}
	AddLight(FVector(0.0f, 0.0f, 2.2f), 1500.0f, 26.0f, FLinearColor(0.25f, 0.85f, 1.0f), Pivot);
}

void AGridCoreEnvironment::BuildAncientGate()
{
	const FVector2D Pos(-26.0f, -188.0f);
	const float H = TerrainHeightMeters(Pos.X, Pos.Y);
	const float GateYaw = FMath::RadiansToDegrees(FMath::Atan2(0.0f - Pos.Y, 0.0f - Pos.X));
	USceneComponent* Pivot = MakePivot(TEXT("GatePivot"), FVector(Pos.X, Pos.Y, H), FRotator(0.0f, GateYaw, 0.0f));

	AddShape(TEXT("Cylinder"), BodyMat, FVector(0.0f, 0.0f, 0.1f), FRotator::ZeroRotator, FVector(38.0f, 38.0f, 0.22f), true, Pivot);
	AddShape(TEXT("Cylinder"), FloorMat, FVector(0.0f, 0.0f, 0.22f), FRotator::ZeroRotator, FVector(34.0f, 34.0f, 0.04f), false, Pivot);
	AddRing(FVector(0.0f, 0.0f, 0.26f), 17.2f, 72, 0.16f, 0.05f, VioletGlow, Pivot);
	AddRing(FVector(0.0f, 0.0f, 0.26f), 8.0f, 40, 0.1f, 0.05f, AmberGlow, Pivot);

	const float RingCenterZ = 13.6f;
	// Outer stone ring made of chunky blocks (ring lies in local YZ plane, facing the core).
	for (int32 Index = 0; Index < 24; ++Index)
	{
		const float A = (static_cast<float>(Index) / 24.0f) * 2.0f * PI;
		const float Roll = FMath::RadiansToDegrees(A) + 90.0f;
		const FVector Loc(0.0f, FMath::Cos(A) * 11.7f, RingCenterZ + FMath::Sin(A) * 11.7f);
		UMaterialInterface* Mat = (Index % 3 == 0) ? WallMat.Get() : BodyMat.Get();
		AddShape(TEXT("Cube"), Mat, Loc, FRotator(0.0f, 0.0f, Roll), FVector(2.5f, 2.9f, 1.95f), true, Pivot);
	}

	// Rotating inner glow ring and drifting shards.
	USceneComponent* RingPivot = MakePivot(TEXT("GateRingPivot"), FVector(0.0f, 0.0f, RingCenterZ), FRotator::ZeroRotator, Pivot);
	UMaterialInstanceDynamic* GateRingMID = MakeGlow(FLinearColor(1.1f, 0.18f, 0.85f));
	{
		TArray<FTransform> RingTransforms;
		for (int32 Index = 0; Index < 36; ++Index)
		{
			const float A = (static_cast<float>(Index) / 36.0f) * 2.0f * PI;
			RingTransforms.Add(MakeTransformMeters(
				FVector(0.0f, FMath::Cos(A) * 9.9f, FMath::Sin(A) * 9.9f),
				FRotator::ZeroRotator,
				FVector((Index % 4 == 0) ? 0.48f : 0.28f)));
		}
		GridCoreVisuals::AddInstancedShapes(this, RingPivot, TEXT("Sphere"), GateRingMID, RingTransforms, false);
	}
	for (int32 Index = 0; Index < 6; ++Index)
	{
		const float A = Index * 1.05f;
		AddShape(TEXT("Cube"), VioletGlow, FVector(0.0f, FMath::Cos(A) * 14.6f, FMath::Sin(A) * 14.6f), FRotator(15.0f * Index, 20.0f * Index, 30.0f * Index), FVector(0.9f, 0.5f, 0.7f), false, RingPivot);
	}

	// Energy veil inside the ring (thin glowing disc facing the core).
	UMaterialInstanceDynamic* PortalMID = MakeBeam(FLinearColor(0.5f, 0.22f, 1.25f), 1.2f, 0.07f);
	AddShape(TEXT("Cylinder"), PortalMID, FVector(0.0f, 0.0f, RingCenterZ), FRotator(90.0f, 0.0f, 0.0f), FVector(19.2f, 19.2f, 0.04f), false, Pivot);

	// Monolith pillars and plinths flanking the ring.
	for (int32 Side = -1; Side <= 1; Side += 2)
	{
		const float Y = Side * 16.0f;
		AddShape(TEXT("Cube"), BodyMat, FVector(0.0f, Y, 7.6f), FRotator(0.0f, 0.0f, Side * 2.0f), FVector(3.2f, 3.2f, 15.2f), true, Pivot);
		AddShape(TEXT("Cube"), WallMat, FVector(0.0f, Y, 15.6f), FRotator(0.0f, 0.0f, 0.0f), FVector(4.2f, 4.2f, 1.0f), true, Pivot);
		AddShape(TEXT("Cube"), WallMat, FVector(0.0f, Y, 0.5f), FRotator::ZeroRotator, FVector(4.8f, 4.8f, 0.8f), true, Pivot);
		AddShape(TEXT("Cube"), (Side < 0) ? VioletGlow.Get() : CyanGlow.Get(), FVector(1.68f, Y, 7.8f), FRotator::ZeroRotator, FVector(0.08f, 0.26f, 11.0f), false, Pivot);
		AddShape(TEXT("Cube"), AmberGlow, FVector(1.7f, Y, 15.6f), FRotator::ZeroRotator, FVector(0.06f, 2.6f, 0.16f), false, Pivot);
	}

	AddLight(FVector(5.0f, 0.0f, 9.0f), 2400.0f, 38.0f, FLinearColor(0.62f, 0.32f, 1.0f), Pivot);
	AddLight(FVector(-4.5f, 0.0f, 14.5f), 1900.0f, 36.0f, FLinearColor(1.0f, 0.25f, 0.8f), Pivot);
	AddLight(FVector(0.0f, 0.0f, 2.0f), 1000.0f, 24.0f, FLinearColor(1.0f, 0.55f, 0.2f), Pivot);
}

void AGridCoreEnvironment::BuildOutpost()
{
	const FVector2D Pos(192.0f, -128.0f);
	const float H = TerrainHeightMeters(Pos.X, Pos.Y);
	USceneComponent* Pivot = MakePivot(TEXT("OutpostPivot"), FVector(Pos.X, Pos.Y, H));

	AddShape(TEXT("Cylinder"), BodyMat, FVector(0.0f, 0.0f, 0.12f), FRotator::ZeroRotator, FVector(30.0f, 30.0f, 0.24f), true, Pivot);
	AddShape(TEXT("Cylinder"), FloorMat, FVector(0.0f, 0.0f, 0.245f), FRotator::ZeroRotator, FVector(27.0f, 27.0f, 0.04f), false, Pivot);
	AddRing(FVector(0.0f, 0.0f, 0.28f), 13.6f, 64, 0.16f, 0.05f, AmberGlow, Pivot);
	AddRing(FVector(0.0f, 0.0f, 0.28f), 5.4f, 36, 0.12f, 0.05f, CyanGlow, Pivot);

	// Hangar / bunker.
	AddShape(TEXT("Cube"), BodyMat, FVector(-4.8f, 5.8f, 2.5f), FRotator(0.0f, 4.0f, 0.0f), FVector(8.8f, 6.0f, 4.4f), true, Pivot);
	AddShape(TEXT("Cube"), WallMat, FVector(-4.8f, 5.8f, 4.95f), FRotator(4.0f, 4.0f, 4.0f), FVector(9.6f, 6.8f, 0.45f), true, Pivot);
	AddShape(TEXT("Cube"), WallMat, FVector(-4.8f, 2.62f, 1.75f), FRotator::ZeroRotator, FVector(3.6f, 0.18f, 2.6f), true, Pivot);
	AddShape(TEXT("Cube"), CyanGlow, FVector(-4.8f, 2.5f, 3.55f), FRotator::ZeroRotator, FVector(6.4f, 0.08f, 0.28f), false, Pivot);
	AddShape(TEXT("Cube"), AmberGlow, FVector(-6.8f, 2.42f, 1.9f), FRotator::ZeroRotator, FVector(0.12f, 0.08f, 2.7f), false, Pivot);
	AddShape(TEXT("Cube"), AmberGlow, FVector(-2.8f, 2.42f, 1.9f), FRotator::ZeroRotator, FVector(0.12f, 0.08f, 2.7f), false, Pivot);
	AddShape(TEXT("Cube"), AmberGlow, FVector(-4.8f, 2.42f, 3.2f), FRotator::ZeroRotator, FVector(4.1f, 0.08f, 0.12f), false, Pivot);
	AddShape(TEXT("Cylinder"), WallMat, FVector(-8.8f, 7.6f, 5.9f), FRotator::ZeroRotator, FVector(1.2f, 1.2f, 2.4f), true, Pivot);
	AddShape(TEXT("Cylinder"), BodyMat, FVector(-1.0f, 7.6f, 5.7f), FRotator::ZeroRotator, FVector(1.0f, 1.0f, 2.0f), true, Pivot);

	// Containers.
	AddShape(TEXT("Cube"), WallMat, FVector(4.4f, 4.2f, 1.35f), FRotator(0.0f, -14.0f, 0.0f), FVector(3.8f, 2.3f, 2.4f), true, Pivot);
	AddShape(TEXT("Cube"), AmberGlow, FVector(4.4f, 4.2f, 2.42f), FRotator(0.0f, -14.0f, 0.0f), FVector(3.0f, 0.08f, 0.08f), false, Pivot);
	AddShape(TEXT("Cube"), BodyMat, FVector(7.6f, 2.0f, 1.3f), FRotator(0.0f, 18.0f, 0.0f), FVector(3.4f, 2.2f, 2.3f), true, Pivot);
	AddShape(TEXT("Cube"), CyanGlow, FVector(7.6f, 2.0f, 2.32f), FRotator(0.0f, 18.0f, 0.0f), FVector(2.6f, 0.07f, 0.08f), false, Pivot);
	AddShape(TEXT("Cube"), WallMat, FVector(3.6f, 7.9f, 1.2f), FRotator(0.0f, 8.0f, 0.0f), FVector(3.2f, 2.1f, 2.1f), true, Pivot);

	// Fuel tanks.
	for (int32 Tank = 0; Tank < 2; ++Tank)
	{
		const float TX = -10.8f;
		const float TY = -3.6f - Tank * 2.8f;
		AddShape(TEXT("Cylinder"), BodyMat, FVector(TX, TY, 2.4f), FRotator::ZeroRotator, FVector(2.0f, 2.0f, 4.4f), true, Pivot);
		AddShape(TEXT("Sphere"), WallMat, FVector(TX, TY, 4.62f), FRotator::ZeroRotator, FVector(2.0f, 2.0f, 0.9f), true, Pivot);
		AddShape(TEXT("Cylinder"), AmberGlow, FVector(TX, TY, 3.1f), FRotator::ZeroRotator, FVector(2.1f, 2.1f, 0.18f), false, Pivot);
	}

	// Comms mast.
	AddShape(TEXT("Cylinder"), WallMat, FVector(9.6f, -7.2f, 6.4f), FRotator::ZeroRotator, FVector(0.34f, 0.34f, 12.4f), true, Pivot);
	AddShape(TEXT("Cube"), WallMat, FVector(9.6f, -7.2f, 8.8f), FRotator(0.0f, 45.0f, 0.0f), FVector(2.8f, 0.12f, 0.12f), false, Pivot);
	AddShape(TEXT("Cube"), WallMat, FVector(9.6f, -7.2f, 10.6f), FRotator(0.0f, -45.0f, 0.0f), FVector(2.2f, 0.1f, 0.1f), false, Pivot);
	AddShape(TEXT("Cylinder"), BodyMat, FVector(9.1f, -7.7f, 10.8f), FRotator(30.0f, 20.0f, 25.0f), FVector(2.2f, 2.2f, 0.26f), true, Pivot);
	AddShape(TEXT("Sphere"), RedGlow, FVector(9.6f, -7.2f, 12.8f), FRotator::ZeroRotator, FVector(0.46f), false, Pivot);
	AddShape(TEXT("Sphere"), AmberGlow, FVector(9.6f, -7.2f, 12.8f), FRotator::ZeroRotator, FVector(0.26f), false, Pivot);

	// Landing pad + parked skiff.
	AddShape(TEXT("Cylinder"), FloorMat, FVector(2.2f, -7.2f, 0.29f), FRotator::ZeroRotator, FVector(10.6f, 10.6f, 0.06f), false, Pivot);
	AddRing(FVector(2.2f, -7.2f, 0.34f), 5.05f, 40, 0.14f, 0.05f, AmberGlow, Pivot);

	USceneComponent* Skiff = MakePivot(TEXT("SkiffPivot"), FVector(2.2f, -7.2f, 1.25f), FRotator(0.0f, -32.0f, 5.0f), Pivot);
	AddShape(TEXT("Sphere"), BodyMat, FVector(0.0f, 0.0f, 0.0f), FRotator::ZeroRotator, FVector(1.9f, 5.0f, 1.05f), true, Skiff);
	AddShape(TEXT("Sphere"), WallMat, FVector(0.0f, 0.7f, 0.48f), FRotator::ZeroRotator, FVector(1.15f, 1.7f, 0.85f), true, Skiff);
	AddShape(TEXT("Cube"), WallMat, FVector(0.0f, 0.2f, 0.0f), FRotator::ZeroRotator, FVector(5.4f, 1.25f, 0.13f), true, Skiff);
	AddShape(TEXT("Cube"), BodyMat, FVector(0.0f, -2.0f, 0.55f), FRotator(0.0f, 0.0f, 0.0f), FVector(0.14f, 1.35f, 1.05f), true, Skiff);
	AddShape(TEXT("Cylinder"), WallMat, FVector(-1.25f, -1.8f, 0.08f), FRotator(0.0f, 0.0f, 90.0f), FVector(0.72f, 0.72f, 1.9f), true, Skiff);
	AddShape(TEXT("Cylinder"), WallMat, FVector(1.25f, -1.8f, 0.08f), FRotator(0.0f, 0.0f, 90.0f), FVector(0.72f, 0.72f, 1.9f), true, Skiff);
	AddShape(TEXT("Sphere"), CyanGlow, FVector(-1.25f, -2.8f, 0.08f), FRotator::ZeroRotator, FVector(0.48f), false, Skiff);
	AddShape(TEXT("Sphere"), CyanGlow, FVector(1.25f, -2.8f, 0.08f), FRotator::ZeroRotator, FVector(0.48f), false, Skiff);
	AddShape(TEXT("Cube"), CyanGlow, FVector(0.0f, 2.42f, 0.72f), FRotator::ZeroRotator, FVector(0.9f, 0.08f, 0.08f), false, Skiff);

	// Crates and light poles.
	for (int32 Index = 0; Index < 7; ++Index)
	{
		const float Angle = Index * 0.9f + 0.4f;
		const float Dist = 8.5f + (Index % 3) * 1.2f;
		const float CX = FMath::Cos(Angle) * Dist;
		const float CY = FMath::Sin(Angle) * Dist;
		const float Size = 0.8f + (Index % 3) * 0.35f;
		AddShape(TEXT("Cube"), (Index % 2 == 0) ? WallMat.Get() : BodyMat.Get(), FVector(CX, CY, 0.28f + Size * 0.5f), FRotator(0.0f, Index * 27.0f, 0.0f), FVector(Size * 1.3f, Size, Size), true, Pivot);
	}
	AddLightPylon(FVector(-9.8f, -9.8f, 0.27f), 4.6f, AmberGlow.Get(), Pivot);
	AddLightPylon(FVector(10.4f, 3.4f, 0.27f), 4.8f, CyanGlow.Get(), Pivot);

	AddLight(FVector(-4.8f, 0.4f, 4.0f), 1700.0f, 24.0f, FLinearColor(1.0f, 0.72f, 0.42f), Pivot);
	AddLight(FVector(4.5f, 4.4f, 3.8f), 1300.0f, 22.0f, FLinearColor(1.0f, 0.6f, 0.25f), Pivot);
	AddLight(FVector(2.2f, -7.0f, 2.4f), 1000.0f, 18.0f, FLinearColor(0.35f, 0.85f, 1.0f), Pivot);
	AddLight(FVector(9.6f, -7.2f, 12.6f), 1500.0f, 32.0f, FLinearColor(1.0f, 0.45f, 0.2f), Pivot);
}

void AGridCoreEnvironment::BuildWreck()
{
	const FVector2D Pos(-198.0f, -84.0f);
	const float H = TerrainHeightMeters(Pos.X, Pos.Y);
	USceneComponent* Pivot = MakePivot(TEXT("WreckPivot"), FVector(Pos.X, Pos.Y, H), FRotator(0.0f, 38.0f, 0.0f));

	// Tilted hauler fuselage and nose.
	AddShape(TEXT("Cylinder"), BodyMat, FVector(0.0f, 0.0f, 2.0f), FRotator(0.0f, 0.0f, 84.0f), FVector(4.6f, 4.6f, 23.0f), true, Pivot);
	AddShape(TEXT("Sphere"), WallMat, FVector(0.6f, -11.8f, 2.1f), FRotator(0.0f, 20.0f, 0.0f), FVector(4.4f, 6.2f, 3.6f), true, Pivot);
	AddShape(TEXT("Cube"), CyanGlow, FVector(0.8f, -11.0f, 3.75f), FRotator(0.0f, 20.0f, 0.0f), FVector(2.4f, 1.5f, 0.28f), false, Pivot);
	AddShape(TEXT("Cube"), AmberGlow, FVector(0.2f, -3.0f, 3.95f), FRotator(0.0f, 0.0f, 0.0f), FVector(0.18f, 5.0f, 0.12f), false, Pivot);
	AddShape(TEXT("Cube"), RedGlow, FVector(2.0f, -1.0f, 2.0f), FRotator(0.0f, 0.0f, 0.0f), FVector(0.1f, 8.5f, 0.22f), false, Pivot);

	// Broken wing and tail.
	AddShape(TEXT("Cube"), WallMat, FVector(5.6f, 1.6f, 2.6f), FRotator(4.0f, 12.0f, -15.0f), FVector(11.5f, 3.5f, 0.36f), true, Pivot);
	AddShape(TEXT("Cube"), AmberGlow, FVector(6.2f, 1.5f, 3.1f), FRotator(4.0f, 12.0f, -15.0f), FVector(9.2f, 0.16f, 0.1f), false, Pivot);
	AddShape(TEXT("Cube"), WallMat, FVector(-4.6f, 2.4f, 1.35f), FRotator(0.0f, -8.0f, 16.0f), FVector(7.0f, 3.0f, 0.32f), true, Pivot);
	AddShape(TEXT("Cube"), BodyMat, FVector(0.0f, 9.9f, 4.8f), FRotator(0.0f, 0.0f, -10.0f), FVector(0.42f, 3.4f, 5.0f), true, Pivot);
	AddShape(TEXT("Cube"), WallMat, FVector(0.0f, 9.4f, 2.9f), FRotator(0.0f, 0.0f, 0.0f), FVector(6.6f, 2.0f, 0.28f), true, Pivot);

	// Twin engine pods with glowing cores.
	for (int32 Side = -1; Side <= 1; Side += 2)
	{
		const float EX = Side * 1.55f;
		AddShape(TEXT("Cylinder"), WallMat, FVector(EX, 9.6f, 2.1f), FRotator(0.0f, 0.0f, 90.0f), FVector(1.5f, 1.5f, 2.8f), true, Pivot);
		AddShape(TEXT("Cylinder"), AmberGlow, FVector(EX, 11.05f, 2.1f), FRotator(0.0f, 0.0f, 90.0f), FVector(1.3f, 1.3f, 0.18f), false, Pivot);
		AddShape(TEXT("Sphere"), RedGlow, FVector(EX, 11.3f, 2.1f), FRotator::ZeroRotator, FVector(0.9f), false, Pivot);
	}

	// Scattered debris and embers.
	FRandomStream Stream(5150);
	for (int32 Index = 0; Index < 14; ++Index)
	{
		const float DX = Stream.FRandRange(-13.0f, 13.0f);
		const float DY = Stream.FRandRange(-16.0f, 16.0f);
		const float Size = Stream.FRandRange(0.5f, 2.2f);
		const float LocalGround = TerrainHeightMeters(Pos.X + DX * FMath::Cos(0.66f) - DY * FMath::Sin(0.66f), Pos.Y + DX * FMath::Sin(0.66f) + DY * FMath::Cos(0.66f)) - H;
		AddShape(TEXT("Cube"), (Index % 2 == 0) ? WallMat.Get() : BodyMat.Get(), FVector(DX, DY, LocalGround + Size * 0.28f), FRotator(Stream.FRandRange(-25.0f, 25.0f), Stream.FRandRange(0.0f, 360.0f), Stream.FRandRange(-25.0f, 25.0f)), FVector(Size * 1.4f, Size, Size * 0.7f), true, Pivot);
	}
	for (int32 Index = 0; Index < 8; ++Index)
	{
		const float DX = Stream.FRandRange(-9.0f, 9.0f);
		const float DY = Stream.FRandRange(-13.0f, 12.0f);
		const float LocalGround = TerrainHeightMeters(Pos.X + DX * FMath::Cos(0.66f) - DY * FMath::Sin(0.66f), Pos.Y + DX * FMath::Sin(0.66f) + DY * FMath::Cos(0.66f)) - H;
		AddShape(TEXT("Cube"), (Index % 2 == 0) ? AmberGlow.Get() : RedGlow.Get(), FVector(DX, DY, LocalGround + 0.25f), FRotator(Stream.FRandRange(0.0f, 360.0f), Stream.FRandRange(0.0f, 360.0f), 0.0f), FVector(0.28f, 0.22f, 0.18f), false, Pivot);
	}

	WreckEmberLight = AddLight(FVector(0.0f, 10.8f, 2.6f), 1900.0f, 28.0f, FLinearColor(1.0f, 0.38f, 0.18f), Pivot);
	AddLight(FVector(3.0f, -5.0f, 4.2f), 800.0f, 20.0f, FLinearColor(0.3f, 0.8f, 1.0f), Pivot);
	AddLight(FVector(-2.0f, 2.0f, 5.0f), 700.0f, 20.0f, FLinearColor(1.0f, 0.35f, 0.15f), Pivot);
}

void AGridCoreEnvironment::BuildFloatingCity()
{
	const FVector2D Pos(128.0f, 210.0f);
	const float H = TerrainHeightMeters(Pos.X, Pos.Y);
	CityBaseLocationMeters = FVector(Pos.X, Pos.Y, H + 30.0f);
	CityPivot = MakePivot(TEXT("FloatingCityPivot"), CityBaseLocationMeters);

	const float CityScale = 0.58f;
	auto AddCityMesh = [this](USceneComponent* Parent, const TCHAR* Name, const FVector& PosM, float Yaw, float Scale)
	{
		const FString Path = FString::Printf(TEXT("/Game/LP_sci_fi_island/Meshes/Interiors/%s.%s"), Name, Name);
		GridCoreVisuals::AddMeshAsset(this, Parent, Path, PosM, FRotator(0.0f, Yaw, 0.0f), FVector(Scale), true);
	};

	// Low-poly floating island from the Fab "Flying Sci-Fi Island City" pack.
	AddCityMesh(CityPivot, TEXT("SM_interiors_island_Island1"), FVector(0.0f, 0.0f, 0.0f), 0.0f, CityScale);

	// Miniature citadel assembled on its plateau.
	const float Top = 63.2f * CityScale;
	AddCityMesh(CityPivot, TEXT("SM_interiors_island_Skyskraper_2"), FVector(-2.5f, 2.5f, Top), 20.0f, CityScale);
	AddCityMesh(CityPivot, TEXT("SM_interiors_island_Skyskraper_1"), FVector(-8.5f, 2.0f, Top), -10.0f, CityScale);
	AddCityMesh(CityPivot, TEXT("SM_interiors_island_Building_2"), FVector(-11.5f, -4.5f, Top), 15.0f, CityScale);
	AddCityMesh(CityPivot, TEXT("SM_interiors_island_Building_1"), FVector(3.0f, -8.5f, Top), -20.0f, CityScale);
	AddCityMesh(CityPivot, TEXT("SM_interiors_island_Planetarium"), FVector(8.0f, -3.5f, Top), 25.0f, CityScale);
	AddCityMesh(CityPivot, TEXT("SM_interiors_island_Antenna"), FVector(10.0f, 4.0f, Top), 0.0f, CityScale);
	AddCityMesh(CityPivot, TEXT("SM_interiors_island_Monument"), FVector(-14.0f, -0.5f, Top), 0.0f, CityScale);
	AddCityMesh(CityPivot, TEXT("SM_interiors_island_Solar_Station"), FVector(-6.5f, 9.5f, Top), 10.0f, CityScale);
	AddCityMesh(CityPivot, TEXT("SM_interiors_island_Landing_Station"), FVector(7.5f, 8.0f, Top), 0.0f, CityScale);
	AddCityMesh(CityPivot, TEXT("SM_interiors_island_Spaceship_1"), FVector(7.5f, 8.0f, Top + 0.1f), 30.0f, CityScale);
	AddCityMesh(CityPivot, TEXT("SM_interiors_island_Crystal_4"), FVector(-12.0f, -9.0f, Top), 0.0f, CityScale);
	AddCityMesh(CityPivot, TEXT("SM_interiors_island_Streetlight_1"), FVector(4.5f, 0.5f, Top), 0.0f, CityScale);
	AddCityMesh(CityPivot, TEXT("SM_interiors_island_Streetlight_1"), FVector(4.5f, 4.5f, Top), 0.0f, CityScale);
	AddCityMesh(CityPivot, TEXT("SM_interiors_island_Streetlight_1"), FVector(-5.5f, 5.5f, Top), 0.0f, CityScale);

	// Thruster beams and glow beneath the island.
	CityBeamMID = MakeBeam(FLinearColor(0.12f, 0.7f, 1.1f), 1.8f, 0.09f);
	AddShape(TEXT("Cylinder"), CityBeamMID, FVector(0.0f, 0.0f, -11.0f), FRotator::ZeroRotator, FVector(2.2f, 2.2f, 22.0f), false, CityPivot);
	UMaterialInstanceDynamic* SideBeam = MakeBeam(FLinearColor(0.55f, 0.3f, 1.15f), 1.4f, 0.08f);
	AddShape(TEXT("Cylinder"), SideBeam, FVector(-8.0f, 4.0f, -8.0f), FRotator::ZeroRotator, FVector(1.2f, 1.2f, 16.0f), false, CityPivot);
	AddShape(TEXT("Cylinder"), SideBeam, FVector(7.0f, -5.0f, -8.0f), FRotator::ZeroRotator, FVector(1.2f, 1.2f, 16.0f), false, CityPivot);
	AddShape(TEXT("Sphere"), CyanGlow, FVector(-8.0f, 4.0f, -0.6f), FRotator::ZeroRotator, FVector(1.6f), false, CityPivot);
	AddShape(TEXT("Sphere"), VioletGlow, FVector(7.0f, -5.0f, -0.6f), FRotator::ZeroRotator, FVector(1.6f), false, CityPivot);
	AddShape(TEXT("Sphere"), CyanGlow, FVector(0.0f, 0.0f, -0.8f), FRotator::ZeroRotator, FVector(2.4f), false, CityPivot);

	AddLight(FVector(0.0f, 0.0f, Top + 16.0f), 18000.0f, 70.0f, FLinearColor(0.45f, 0.75f, 1.0f), CityPivot);
	AddLight(FVector(0.0f, 0.0f, Top * 0.5f), 14000.0f, 60.0f, FLinearColor(0.65f, 0.42f, 1.0f), CityPivot);
	AddLight(FVector(0.0f, 0.0f, -2.0f), 12000.0f, 55.0f, FLinearColor(0.25f, 0.85f, 1.0f), CityPivot);
}

void AGridCoreEnvironment::BuildHorizon()
{
	// Procedural rim megastructures.
	struct FTowerSpec
	{
		float AngleDeg;
		float Radius;
		float Height;
		float Width;
		int32 ColorIndex;
	};
	const FTowerSpec Towers[] = {
		{ 12.0f, 300.0f, 92.0f, 13.0f, 0 },
		{ 158.0f, 302.0f, 86.0f, 12.0f, 3 },
		{ 198.0f, 325.0f, 132.0f, 17.0f, 1 },
		{ 236.0f, 304.0f, 96.0f, 13.0f, 2 },
		{ 268.0f, 320.0f, 104.0f, 15.0f, 0 },
		{ 302.0f, 300.0f, 88.0f, 12.0f, 3 },
		{ 336.0f, 326.0f, 120.0f, 15.0f, 1 },
	};
	for (int32 Index = 0; Index < UE_ARRAY_COUNT(Towers); ++Index)
	{
		const FTowerSpec& Spec = Towers[Index];
		const float Angle = FMath::DegreesToRadians(Spec.AngleDeg);
		const float X = FMath::Cos(Angle) * Spec.Radius;
		const float Y = FMath::Sin(Angle) * Spec.Radius;
		const float Ground = TerrainHeightMeters(X, Y);
		UMaterialInstanceDynamic* BandMat = (Spec.ColorIndex == 0) ? CyanGlow.Get() : ((Spec.ColorIndex == 1) ? GreenGlow.Get() : ((Spec.ColorIndex == 2) ? MagentaGlow.Get() : AmberGlow.Get()));
		const float BaseZ = Ground - 4.0f;
		AddShape(TEXT("Cylinder"), BodyMat, FVector(X, Y, BaseZ + Spec.Height * 0.5f), FRotator::ZeroRotator, FVector(Spec.Width, Spec.Width, Spec.Height), false);
		AddShape(TEXT("Cylinder"), WallMat, FVector(X, Y, BaseZ + Spec.Height + 1.8f), FRotator::ZeroRotator, FVector(Spec.Width * 0.55f, Spec.Width * 0.55f, 4.6f), false);
		AddShape(TEXT("Cylinder"), WallMat, FVector(X, Y, BaseZ + Spec.Height + 8.0f), FRotator::ZeroRotator, FVector(Spec.Width * 0.14f, Spec.Width * 0.14f, 12.0f), false);
		for (int32 Band = 1; Band <= 3; ++Band)
		{
			const float BandZ = BaseZ + Spec.Height * (0.25f + Band * 0.18f);
			AddShape(TEXT("Cylinder"), BandMat, FVector(X, Y, BandZ), FRotator::ZeroRotator, FVector(Spec.Width * 1.06f, Spec.Width * 1.06f, 0.9f), false);
		}
		AddShape(TEXT("Sphere"), BandMat, FVector(X, Y, BaseZ + Spec.Height + 9.3f), FRotator::ZeroRotator, FVector(1.6f), false);
	}

	// Stylized Fab skyscrapers on the horizon (two hero meshes reused at varying scale/yaw).
	struct FSkyscraperSpec
	{
		const TCHAR* Path;
		float AngleDeg;
		float Radius;
		float Scale;
		float Yaw;
	};
	const FSkyscraperSpec Skyscrapers[] = {
		{ TEXT("/Game/Free_5_Samples/Static_Meshes/SM_Skyscraper_B1_070.SM_Skyscraper_B1_070"), 52.0f, 302.0f, 1.1f, 25.0f },
		{ TEXT("/Game/Free_5_Samples/Static_Meshes/SM_Skyscraper_B1_082.SM_Skyscraper_B1_082"), 118.0f, 312.0f, 1.6f, 110.0f },
		{ TEXT("/Game/Free_5_Samples/Static_Meshes/SM_Skyscraper_B1_070.SM_Skyscraper_B1_070"), 205.0f, 298.0f, 0.9f, 190.0f },
		{ TEXT("/Game/Free_5_Samples/Static_Meshes/SM_Skyscraper_B1_082.SM_Skyscraper_B1_082"), 295.0f, 308.0f, 1.5f, 300.0f },
	};
	for (int32 Index = 0; Index < UE_ARRAY_COUNT(Skyscrapers); ++Index)
	{
		const FSkyscraperSpec& Spec = Skyscrapers[Index];
		const float Angle = FMath::DegreesToRadians(Spec.AngleDeg);
		const float X = FMath::Cos(Angle) * Spec.Radius;
		const float Y = FMath::Sin(Angle) * Spec.Radius;
		const float Ground = TerrainHeightMeters(X, Y) - 3.0f;
		GridCoreVisuals::AddMeshAsset(
			this,
			RootComponent,
			FString(Spec.Path),
			FVector(X, Y, Ground),
			FRotator(0.0f, Spec.Yaw, 0.0f),
			FVector(Spec.Scale),
			false);
	}
}

void AGridCoreEnvironment::BuildRoutes()
{
	struct FRouteSpec
	{
		FVector2D Target;
		UMaterialInstanceDynamic* Material;
		float Bend;
	};
	const FRouteSpec Routes[] = {
		{ FVector2D(-125.0f, 140.0f), CyanGlow.Get(), -16.0f },
		{ FVector2D(100.0f, 140.0f), MagentaGlow.Get(), 16.0f },
		{ FVector2D(-26.0f, -188.0f), VioletGlow.Get(), -16.0f },
		{ FVector2D(192.0f, -128.0f), AmberGlow.Get(), 20.0f },
		{ FVector2D(-198.0f, -84.0f), RedGlow.Get(), -24.0f },
	};

	TArray<FTransform> PostTransforms;
	TArray<FTransform> CapTransforms[5];
	FRandomStream SeedStream(31415);

	for (int32 RouteIndex = 0; RouteIndex < UE_ARRAY_COUNT(Routes); ++RouteIndex)
	{
		const FRouteSpec& Route = Routes[RouteIndex];
		const FVector2D Dir = Route.Target.GetSafeNormal();
		const FVector2D Start = Dir * 19.6f;
		const FVector2D End = Route.Target - Dir * 11.5f;
		const FVector2D Mid = (Start + End) * 0.5f;
		const FVector2D Perp(-Dir.Y, Dir.X);
		const FVector2D Control = Mid + Perp * Route.Bend;
		const float LengthEstimate = (End - Start).Size() * 1.08f;
		const int32 Samples = FMath::Clamp(FMath::RoundToInt(LengthEstimate / 2.3f), 12, 160);

		TArray<FTransform> Tiles;
		Tiles.Reserve(Samples);
		FVector2D Prev = Start;
		for (int32 Sample = 0; Sample <= Samples; ++Sample)
		{
			const float T = static_cast<float>(Sample) / Samples;
			const float U = 1.0f - T;
			const FVector2D P = Start * (U * U) + Control * (2.0f * U * T) + End * (T * T);
			const FVector2D Tangent = (Control - Start) * (2.0f * U) + (End - Control) * (2.0f * T);
			const FVector2D Dir2D = (Sample == 0) ? (P - Prev) : Tangent;
			const FVector2D SafeTangent = Dir2D.IsNearlyZero() ? Dir : Dir2D.GetSafeNormal();
			const float Yaw = FMath::RadiansToDegrees(FMath::Atan2(SafeTangent.Y, SafeTangent.X));
			const float Ground = TerrainHeightMeters(P.X, P.Y);
			Tiles.Add(MakeTransformMeters(FVector(P.X, P.Y, Ground + 0.085f), FRotator(0.0f, Yaw, 0.0f), FVector(1.85f, 0.44f, 0.06f)));

			if (Sample > 2 && Sample < Samples - 2 && Sample % 12 == 0)
			{
				PostTransforms.Add(MakeTransformMeters(FVector(P.X, P.Y, Ground + 1.35f), FRotator::ZeroRotator, FVector(0.26f, 0.26f, 2.7f)));
				CapTransforms[RouteIndex].Add(MakeTransformMeters(FVector(P.X, P.Y, Ground + 2.86f), FRotator::ZeroRotator, FVector(0.46f)));
			}
			Prev = P;
		}
		GridCoreVisuals::AddInstancedShapes(this, RootComponent, TEXT("Cube"), Route.Material, Tiles, false);
		GridCoreVisuals::AddInstancedShapes(this, RootComponent, TEXT("Sphere"), Route.Material, CapTransforms[RouteIndex], false);
	}
	GridCoreVisuals::AddInstancedShapes(this, RootComponent, TEXT("Cylinder"), BodyMat, PostTransforms, false);
}

void AGridCoreEnvironment::BuildScatter()
{
	FRandomStream Stream(1337);
	auto RandomFrontierPoint = [&Stream](float MinRadius, float MaxRadius) -> FVector2D
	{
		const float Angle = Stream.FRandRange(0.0f, 2.0f * PI);
		const float Radius = FMath::Sqrt(Stream.FRandRange((MinRadius * MinRadius) / (MaxRadius * MaxRadius), 1.0f)) * MaxRadius;
		return FVector2D(FMath::Cos(Angle) * Radius, FMath::Sin(Angle) * Radius);
	};

	// Boulders (two instanced silhouettes).
	TArray<FTransform> RockSpheres;
	TArray<FTransform> RockCubes;
	for (int32 Attempt = 0; Attempt < 900 && (RockSpheres.Num() < 240 || RockCubes.Num() < 120); ++Attempt)
	{
		const FVector2D P = RandomFrontierPoint(26.0f, 336.0f);
		if (NearLandmark(P.X, P.Y, 17.0f))
		{
			continue;
		}
		const float Ground = TerrainHeightMeters(P.X, P.Y);
		if (RockSpheres.Num() < 240 && (Attempt % 5) < 3)
		{
			const float SX = Stream.FRandRange(1.2f, 4.4f);
			const float SY = Stream.FRandRange(1.0f, 3.6f);
			const float SZ = Stream.FRandRange(0.7f, 2.4f);
			RockSpheres.Add(MakeTransformMeters(
				FVector(P.X, P.Y, Ground + SZ * 0.2f),
				FRotator(Stream.FRandRange(-12.0f, 12.0f), Stream.FRandRange(0.0f, 360.0f), Stream.FRandRange(-12.0f, 12.0f)),
				FVector(SX, SY, SZ)));
		}
		else if (RockCubes.Num() < 120)
		{
			const float Size = Stream.FRandRange(0.9f, 3.2f);
			RockCubes.Add(MakeTransformMeters(
				FVector(P.X, P.Y, Ground + Size * 0.12f),
				FRotator(Stream.FRandRange(-25.0f, 25.0f), Stream.FRandRange(0.0f, 360.0f), Stream.FRandRange(-25.0f, 25.0f)),
				FVector(Size * 1.3f, Size, Size * 0.7f)));
		}
	}
	GridCoreVisuals::AddInstancedShapes(this, RootComponent, TEXT("Sphere"), RockMat, RockSpheres, false);
	GridCoreVisuals::AddInstancedShapes(this, RootComponent, TEXT("Cube"), RockMat, RockCubes, false);

	// Sparse wild crystals outside the basin and bioluminescent stalks.
	TArray<FTransform> WildCrystals[3];
	TArray<FTransform> Stalks;
	TArray<FTransform> TipsGreen;
	TArray<FTransform> TipsCyan;
	for (int32 Attempt = 0; Attempt < 700 && (WildCrystals[0].Num() + WildCrystals[1].Num() + WildCrystals[2].Num() < 75 || Stalks.Num() < 90); ++Attempt)
	{
		const FVector2D P = RandomFrontierPoint(30.0f, 330.0f);
		if (NearLandmark(P.X, P.Y, 18.0f))
		{
			continue;
		}
		const float Ground = TerrainHeightMeters(P.X, P.Y);
		const int32 CrystalCount = WildCrystals[0].Num() + WildCrystals[1].Num() + WildCrystals[2].Num();
		if (CrystalCount < 75 && (Attempt % 3) != 0)
		{
			const float Width = Stream.FRandRange(0.5f, 1.3f);
			const float Height = Stream.FRandRange(1.4f, 4.8f);
			WildCrystals[Attempt % 3].Add(MakeTransformMeters(
				FVector(P.X, P.Y, Ground + Height * 0.44f),
				FRotator(Stream.FRandRange(-15.0f, 15.0f), Stream.FRandRange(0.0f, 360.0f), Stream.FRandRange(-15.0f, 15.0f)),
				FVector(Width, Width, Height)));
		}
		else if (Stalks.Num() < 90)
		{
			const float Height = Stream.FRandRange(1.2f, 3.0f);
			const FRotator Tilt(Stream.FRandRange(-8.0f, 8.0f), Stream.FRandRange(0.0f, 360.0f), Stream.FRandRange(-8.0f, 8.0f));
			Stalks.Add(MakeTransformMeters(FVector(P.X, P.Y, Ground + Height * 0.5f), Tilt, FVector(0.1f, 0.1f, Height)));
			const FVector TipLoc(P.X, P.Y, Ground + Height + 0.08f);
			if (Attempt % 2 == 0)
			{
				TipsGreen.Add(MakeTransformMeters(TipLoc, FRotator::ZeroRotator, FVector(0.38f)));
			}
			else
			{
				TipsCyan.Add(MakeTransformMeters(TipLoc, FRotator::ZeroRotator, FVector(0.38f)));
			}
		}
	}
	GridCoreVisuals::AddInstancedShapes(this, RootComponent, TEXT("Cone"), CrystalMagenta, WildCrystals[0], false);
	GridCoreVisuals::AddInstancedShapes(this, RootComponent, TEXT("Cone"), CrystalViolet, WildCrystals[1], false);
	GridCoreVisuals::AddInstancedShapes(this, RootComponent, TEXT("Cone"), CrystalCyan, WildCrystals[2], false);
	GridCoreVisuals::AddInstancedShapes(this, RootComponent, TEXT("Cylinder"), RockMat, Stalks, false);
	GridCoreVisuals::AddInstancedShapes(this, RootComponent, TEXT("Sphere"), GreenGlow, TipsGreen, false);
	GridCoreVisuals::AddInstancedShapes(this, RootComponent, TEXT("Sphere"), CyanGlow, TipsCyan, false);
}

void AGridCoreEnvironment::BuildDrones()
{
	for (int32 Index = 0; Index < 4; ++Index)
	{
		USceneComponent* Pivot = MakePivot(FString::Printf(TEXT("DronePivot%d"), Index), FVector(0.0f, 0.0f, 30.0f));
		AddShape(TEXT("Cube"), WallMat, FVector(0.0f, 0.0f, 0.0f), FRotator::ZeroRotator, FVector(2.3f, 1.1f, 0.34f), false, Pivot);
		AddShape(TEXT("Cube"), BodyMat, FVector(-0.2f, 0.0f, 0.28f), FRotator::ZeroRotator, FVector(1.2f, 0.75f, 0.24f), false, Pivot);
		AddShape(TEXT("Sphere"), CyanGlow, FVector(0.95f, 0.0f, 0.05f), FRotator::ZeroRotator, FVector(0.42f), false, Pivot);
		AddShape(TEXT("Sphere"), (Index % 2 == 0) ? AmberGlow.Get() : CyanGlow.Get(), FVector(-1.1f, 0.0f, 0.05f), FRotator::ZeroRotator, FVector(0.5f), false, Pivot);
		AddShape(TEXT("Cube"), (Index % 2 == 0) ? AmberGlow.Get() : CyanGlow.Get(), FVector(-0.4f, 0.0f, 0.55f), FRotator::ZeroRotator, FVector(0.9f, 0.14f, 0.1f), false, Pivot);
		DronePivots.Add(Pivot);
	}
}

void AGridCoreEnvironment::SetCoreMood(EGridCoreMood NewMood)
{
	CoreMood = NewMood;
	FLinearColor GlowColor(0.08f, 0.9f, 1.3f);
	FLinearColor LightColor(0.35f, 0.9f, 1.0f);
	switch (NewMood)
	{
	case EGridCoreMood::Thinking:
		GlowColor = FLinearColor(1.5f, 0.58f, 0.08f);
		LightColor = FLinearColor(1.0f, 0.62f, 0.25f);
		break;
	case EGridCoreMood::Speaking:
		GlowColor = FLinearColor(0.2f, 1.25f, 1.8f);
		LightColor = FLinearColor(0.45f, 0.95f, 1.0f);
		break;
	case EGridCoreMood::Error:
		GlowColor = FLinearColor(1.55f, 0.1f, 0.16f);
		LightColor = FLinearColor(1.0f, 0.25f, 0.32f);
		break;
	default:
		break;
	}
	if (CoreMoodRingMID)
	{
		CoreMoodRingMID->SetVectorParameterValue(TEXT("GlowColor"), GlowColor);
	}
	if (CoreMoodSigilMID)
	{
		CoreMoodSigilMID->SetVectorParameterValue(TEXT("GlowColor"), GlowColor);
	}
	if (CoreMoodBeamMID)
	{
		CoreMoodBeamMID->SetVectorParameterValue(TEXT("GlowColor"), GlowColor * 0.8f);
	}
	if (CorePulseLight)
	{
		CorePulseLight->SetLightColor(LightColor);
	}
}

void AGridCoreEnvironment::Tick(float DeltaSeconds)
{
	Super::Tick(DeltaSeconds);
	Elapsed += DeltaSeconds;

	if (CoreRingPivotA)
	{
		CoreRingPivotA->SetRelativeRotation(FRotator(10.0f + FMath::Sin(Elapsed * 0.5f) * 4.0f, Elapsed * 8.0f, 6.0f));
	}
	if (CoreRingPivotB)
	{
		CoreRingPivotB->SetRelativeRotation(FRotator(-22.0f, Elapsed * -5.5f, 36.0f));
	}
	if (CoreSigilPivot)
	{
		CoreSigilPivot->SetRelativeRotation(FRotator(Elapsed * 16.0f, 0.0f, 0.0f));
	}
	if (CorePulseLight)
	{
		float Base = 1800.0f;
		float Rate = 1.7f;
		if (CoreMood == EGridCoreMood::Thinking)
		{
			Base = 2100.0f;
			Rate = 3.2f;
		}
		else if (CoreMood == EGridCoreMood::Speaking)
		{
			Base = 2500.0f;
			Rate = 8.0f;
		}
		else if (CoreMood == EGridCoreMood::Error)
		{
			Base = 1900.0f;
			Rate = 4.6f;
		}
		CorePulseLight->SetIntensity(Base + FMath::Sin(Elapsed * Rate) * Base * 0.18f);
	}
	if (CoreMoodBeamMID)
	{
		CoreMoodBeamMID->SetScalarParameterValue(TEXT("Strength"), 1.4f + FMath::Sin(Elapsed * 1.4f) * 0.3f);
	}
	if (RelayRingPivot)
	{
		RelayRingPivot->SetRelativeRotation(FRotator(0.0f, Elapsed * 14.0f, 0.0f));
	}
	if (RelayBeaconLight)
	{
		const float Blink = FMath::Max(0.0f, FMath::Sin(Elapsed * 3.2f));
		RelayBeaconLight->SetIntensity(1100.0f + Blink * 2200.0f);
	}
	if (CityPivot)
	{
		const FVector Bob(0.0f, 0.0f, FMath::Sin(Elapsed * 0.35f) * 1.5f);
		CityPivot->SetRelativeLocation((CityBaseLocationMeters + Bob) * 100.0f);
		CityPivot->SetRelativeRotation(FRotator(0.0f, Elapsed * 1.1f, 0.0f));
	}
	if (CityBeamMID)
	{
		CityBeamMID->SetScalarParameterValue(TEXT("Strength"), 1.8f + FMath::Sin(Elapsed * 2.1f) * 0.35f);
	}
	if (WreckEmberLight)
	{
		WreckEmberLight->SetIntensity(1500.0f + (0.5f + 0.5f * FMath::Sin(Elapsed * 5.6f + FMath::Sin(Elapsed * 2.3f))) * 1100.0f);
	}
	for (int32 Index = 0; Index < CrystalOrbs.Num(); ++Index)
	{
		if (UStaticMeshComponent* Orb = CrystalOrbs[Index])
		{
			const float Phase = Elapsed * (0.26f + Index * 0.05f) + Index * 1.7f;
			const float Radius = 6.5f + (Index % 3) * 4.2f;
			const float Height = 3.8f + (Index % 4) * 1.8f + FMath::Sin(Phase * 1.4f) * 0.9f;
			Orb->SetRelativeLocation(FVector(FMath::Cos(Phase) * Radius, FMath::Sin(Phase) * Radius, Height) * 100.0f);
		}
	}

	const FVector2D DroneCenters[] = {
		FVector2D(0.0f, 0.0f),
		FVector2D(100.0f, 140.0f),
		FVector2D(192.0f, -128.0f),
		FVector2D(-26.0f, -188.0f),
	};
	for (int32 Index = 0; Index < DronePivots.Num(); ++Index)
	{
		USceneComponent* Pivot = DronePivots[Index];
		if (!Pivot)
		{
			continue;
		}
		const float Speed = 0.11f + Index * 0.02f;
		const float Phase = Elapsed * Speed + Index * 1.35f;
		const float Radius = 62.0f + Index * 16.0f;
		const FVector2D Center = DroneCenters[Index % UE_ARRAY_COUNT(DroneCenters)];
		const float X = Center.X + FMath::Cos(Phase) * Radius;
		const float Y = Center.Y + FMath::Sin(Phase) * Radius;
		const float Ground = TerrainHeightMeters(Center.X, Center.Y);
		const float Z = Ground + 24.0f + Index * 5.0f + FMath::Sin(Elapsed * 0.8f + Index) * 2.2f;
		Pivot->SetRelativeLocation(FVector(X, Y, Z) * 100.0f);
		Pivot->SetRelativeRotation(FRotator(0.0f, FMath::RadiansToDegrees(Phase) + 90.0f, -8.0f));
	}
}
