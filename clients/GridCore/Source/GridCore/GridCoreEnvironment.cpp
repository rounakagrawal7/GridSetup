#include "GridCoreEnvironment.h"

#include "Components/PointLightComponent.h"
#include "Components/SceneComponent.h"
#include "Components/StaticMeshComponent.h"
#include "Engine/World.h"
#include "GridCoreVisuals.h"
#include "Materials/MaterialInstanceDynamic.h"

AGridCoreEnvironment::AGridCoreEnvironment()
{
	PrimaryActorTick.bCanEverTick = true;
	RootComponent = CreateDefaultSubobject<USceneComponent>(TEXT("Root"));
}

void AGridCoreEnvironment::BeginPlay()
{
	Super::BeginPlay();
	if (!bBuilt)
	{
		BuildRoom();
		bBuilt = true;
	}
}

void AGridCoreEnvironment::BuildRoom()
{
	UMaterialInterface* FloorMat = GridCoreVisuals::GridMaterial(TEXT("M_GridFloor"));
	UMaterialInterface* WallMat = GridCoreVisuals::GridMaterial(TEXT("M_GridWall"));
	UMaterialInterface* BodyMat = GridCoreVisuals::GridMaterial(TEXT("M_GridBody"));
	UMaterialInterface* GlowMat = GridCoreVisuals::GridMaterial(TEXT("M_GridGlow"));
	UMaterialInterface* LineMat = GridCoreVisuals::GridMaterial(TEXT("M_GridLine"));

	UMaterialInstanceDynamic* CyanGlow = GlowMat ? UMaterialInstanceDynamic::Create(GlowMat, this) : nullptr;
	if (CyanGlow)
	{
		CyanGlow->SetVectorParameterValue(TEXT("GlowColor"), FLinearColor(0.02f, 0.2f, 0.34f));
	}
	UMaterialInstanceDynamic* GreenGlow = GlowMat ? UMaterialInstanceDynamic::Create(GlowMat, this) : nullptr;
	if (GreenGlow)
	{
		GreenGlow->SetVectorParameterValue(TEXT("GlowColor"), FLinearColor(0.02f, 0.24f, 0.12f));
	}

	auto Add = [this](const TCHAR* Shape, UMaterialInterface* Material, const FVector& Location, const FRotator& Rotation, const FVector& Scale, bool bCastShadow = false)
	{
		if (UStaticMeshComponent* Component = GridCoreVisuals::AddShape(
				this, RootComponent, Shape, Material, Location, Rotation, Scale, bCastShadow))
		{
			Shapes.Add(Component);
			return Component;
		}
		return static_cast<UStaticMeshComponent*>(nullptr);
	};

	// Dark chamber shell.
	Add(TEXT("Cube"), FloorMat, FVector(0.0f, 0.0f, -0.12f), FRotator::ZeroRotator, FVector(24.0f, 24.0f, 0.24f), true);
	Add(TEXT("Cube"), WallMat, FVector(0.0f, 12.0f, 4.2f), FRotator::ZeroRotator, FVector(24.0f, 0.4f, 8.6f), true);
	Add(TEXT("Cube"), WallMat, FVector(-12.0f, 0.0f, 4.2f), FRotator::ZeroRotator, FVector(0.4f, 24.0f, 8.6f), true);
	Add(TEXT("Cube"), WallMat, FVector(12.0f, 0.0f, 4.2f), FRotator::ZeroRotator, FVector(0.4f, 24.0f, 8.6f), true);
	Add(TEXT("Cube"), WallMat, FVector(0.0f, 0.0f, 8.4f), FRotator::ZeroRotator, FVector(24.0f, 24.0f, 0.3f), true);

	// Floor grid lines (subtle emissive).
	for (int32 Index = -10; Index <= 10; Index += 2)
	{
		const float Offset = static_cast<float>(Index);
		Add(TEXT("Cube"), LineMat, FVector(Offset, 0.0f, 0.006f), FRotator::ZeroRotator, FVector(0.025f, 22.0f, 0.008f));
		Add(TEXT("Cube"), LineMat, FVector(0.0f, Offset, 0.007f), FRotator::ZeroRotator, FVector(22.0f, 0.025f, 0.008f));
	}

	// Reactor dais.
	Add(TEXT("Cylinder"), BodyMat, FVector(0.0f, 0.0f, 0.06f), FRotator::ZeroRotator, FVector(3.0f, 3.0f, 0.12f), true);
	Add(TEXT("Cylinder"), FloorMat, FVector(0.0f, 0.0f, 0.135f), FRotator::ZeroRotator, FVector(2.35f, 2.35f, 0.035f), false);
	Add(TEXT("Cylinder"), CyanGlow, FVector(0.0f, 0.0f, 0.16f), FRotator::ZeroRotator, FVector(0.55f, 0.55f, 0.025f), false);

	DaisRingPivot = NewObject<USceneComponent>(this, TEXT("DaisRingPivot"));
	DaisRingPivot->SetMobility(EComponentMobility::Movable);
	DaisRingPivot->SetupAttachment(RootComponent);
	DaisRingPivot->SetRelativeLocation(FVector(0.0f, 0.0f, 19.0f));
	DaisRingPivot->RegisterComponent();

	const int32 RingCount = 36;
	for (int32 Index = 0; Index < RingCount; ++Index)
	{
		const float Angle = (static_cast<float>(Index) / RingCount) * 2.0f * PI;
		const float Radius = 2.45f;
		const FVector Location(FMath::Cos(Angle) * Radius, FMath::Sin(Angle) * Radius, 0.0f);
		const FRotator Rotation(0.0f, FMath::RadiansToDegrees(Angle) + 90.0f, 0.0f);
		UMaterialInterface* Material = (Index % 3 == 0) ? CyanGlow : GreenGlow;
		if (UStaticMeshComponent* Segment = GridCoreVisuals::AddShape(
				this,
				DaisRingPivot,
				TEXT("Cube"),
				Material,
				Location,
				Rotation,
				FVector(0.28f, 0.065f, 0.028f)))
		{
			Shapes.Add(Segment);
		}
	}

	// Corner pylons with glowing strips.
	const FVector2D Corners[] = {
		FVector2D(-9.0f, 8.8f),
		FVector2D(9.0f, 8.8f),
		FVector2D(-9.0f, -8.8f),
		FVector2D(9.0f, -8.8f),
	};
	for (int32 Index = 0; Index < 4; ++Index)
	{
		const FVector2D Corner = Corners[Index];
		Add(TEXT("Cube"), BodyMat, FVector(Corner.X, Corner.Y, 2.8f), FRotator::ZeroRotator, FVector(0.5f, 0.5f, 5.6f), true);
		Add(
			TEXT("Cube"),
			(Index % 2 == 0) ? GreenGlow : CyanGlow,
			FVector(Corner.X - FMath::Sign(Corner.X) * 0.28f, Corner.Y - FMath::Sign(Corner.Y) * 0.28f, 2.7f),
			FRotator::ZeroRotator,
			FVector(0.08f, 0.08f, 4.4f));
	}

	// Back wall accent ribs.
	for (int32 Index = -3; Index <= 3; ++Index)
	{
		const float X = static_cast<float>(Index) * 3.2f;
		Add(TEXT("Cube"), (Index % 2 == 0) ? CyanGlow : GreenGlow, FVector(X, 11.76f, 4.4f), FRotator::ZeroRotator, FVector(0.07f, 0.05f, 6.4f));
	}

	// Room lighting.
	auto AddLight = [this](const FVector& Location, float Intensity, float Radius, const FLinearColor& Color)
	{
		UPointLightComponent* Light = NewObject<UPointLightComponent>(this);
		Light->SetMobility(EComponentMobility::Movable);
		Light->SetupAttachment(RootComponent);
		Light->SetRelativeLocation(Location * 100.0f);
		Light->SetIntensity(Intensity);
		Light->SetAttenuationRadius(Radius * 100.0f);
		Light->SetLightColor(Color);
		Light->SetCastShadows(false);
		Light->RegisterComponent();
		return Light;
	};
	KeyLight = AddLight(FVector(0.0f, -1.0f, 3.4f), KeyLightBase, 18.0f, FLinearColor(0.45f, 1.0f, 0.8f));
	FillLight = AddLight(FVector(-6.5f, -4.0f, 4.8f), FillLightBase, 20.0f, FLinearColor(0.3f, 0.75f, 1.0f));
	RimLight = AddLight(FVector(0.0f, 7.5f, 4.0f), RimLightBase, 20.0f, FLinearColor(0.3f, 1.0f, 0.62f));
}

void AGridCoreEnvironment::Tick(float DeltaSeconds)
{
	Super::Tick(DeltaSeconds);
	Elapsed += DeltaSeconds;

	if (DaisRingPivot)
	{
		DaisRingPivot->SetRelativeRotation(FRotator(0.0f, Elapsed * 10.0f, 0.0f));
	}
	if (KeyLight)
	{
		KeyLight->SetIntensity(KeyLightBase + FMath::Sin(Elapsed * 1.6f) * 120.0f);
	}
	if (FillLight)
	{
		FillLight->SetIntensity(FillLightBase + FMath::Sin(Elapsed * 1.1f + 1.2f) * 70.0f);
	}
	if (RimLight)
	{
		RimLight->SetIntensity(RimLightBase + FMath::Sin(Elapsed * 1.9f + 2.4f) * 100.0f);
	}
}
