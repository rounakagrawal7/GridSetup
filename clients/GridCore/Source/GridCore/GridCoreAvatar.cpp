#include "GridCoreAvatar.h"

#include "Components/PointLightComponent.h"
#include "Components/SceneComponent.h"
#include "Components/StaticMeshComponent.h"
#include "GridCoreVisuals.h"
#include "Materials/MaterialInstanceDynamic.h"

AGridCoreAvatar::AGridCoreAvatar()
{
	PrimaryActorTick.bCanEverTick = true;
	RootComponent = CreateDefaultSubobject<USceneComponent>(TEXT("Root"));
}

void AGridCoreAvatar::BeginPlay()
{
	Super::BeginPlay();
	if (!bBuilt)
	{
		BuildAvatar();
		bBuilt = true;
	}
}

void AGridCoreAvatar::BuildAvatar()
{
	UMaterialInterface* BodyMat = GridCoreVisuals::GridMaterial(TEXT("M_GridBody"));
	UMaterialInterface* GlowMat = GridCoreVisuals::GridMaterial(TEXT("M_GridGlow"));

	AvatarRoot = NewObject<USceneComponent>(this, TEXT("AvatarRoot"));
	AvatarRoot->SetMobility(EComponentMobility::Movable);
	AvatarRoot->SetupAttachment(RootComponent);
	AvatarRoot->SetRelativeLocation(FVector(0.0f, 0.0f, 22.0f));
	AvatarRoot->RegisterComponent();

	GlowMID = GlowMat ? UMaterialInstanceDynamic::Create(GlowMat, this) : nullptr;
	RingMID = GlowMat ? UMaterialInstanceDynamic::Create(GlowMat, this) : nullptr;
	VisorMID = GlowMat ? UMaterialInstanceDynamic::Create(GlowMat, this) : nullptr;

	auto Add = [this](const TCHAR* Shape, UMaterialInterface* Material, const FVector& Location, const FRotator& Rotation, const FVector& Scale, USceneComponent* Parent = nullptr, bool bCastShadow = true)
	{
		USceneComponent* AttachParent = Parent ? Parent : AvatarRoot.Get();
		UStaticMeshComponent* Component = GridCoreVisuals::AddShape(
			this, AttachParent, Shape, Material, Location, Rotation, Scale, bCastShadow);
		if (Component)
		{
			AvatarShapes.Add(Component);
		}
		return Component;
	};

	// Floating armoured core body.
	Add(TEXT("Sphere"), BodyMat, FVector(0.0f, 0.0f, 1.62f), FRotator::ZeroRotator, FVector(0.82f, 0.64f, 1.05f));
	Add(TEXT("Cylinder"), BodyMat, FVector(0.0f, 0.0f, 2.12f), FRotator::ZeroRotator, FVector(0.2f, 0.2f, 0.2f));
	Add(TEXT("Sphere"), BodyMat, FVector(0.0f, 0.0f, 2.58f), FRotator::ZeroRotator, FVector(0.56f, 0.52f, 0.6f));
	Visor = Add(TEXT("Cube"), VisorMID, FVector(0.0f, -0.46f, 2.62f), FRotator::ZeroRotator, FVector(0.4f, 0.075f, 0.12f), nullptr, false);

	// Shoulders and arms.
	Add(TEXT("Sphere"), BodyMat, FVector(-0.66f, 0.0f, 1.94f), FRotator::ZeroRotator, FVector(0.34f, 0.32f, 0.34f));
	Add(TEXT("Sphere"), BodyMat, FVector(0.66f, 0.0f, 1.94f), FRotator::ZeroRotator, FVector(0.34f, 0.32f, 0.34f));
	Add(TEXT("Cylinder"), BodyMat, FVector(-0.86f, 0.0f, 1.4f), FRotator::ZeroRotator, FVector(0.16f, 0.16f, 0.56f));
	Add(TEXT("Cylinder"), BodyMat, FVector(0.86f, 0.0f, 1.4f), FRotator::ZeroRotator, FVector(0.16f, 0.16f, 0.56f));
	Add(TEXT("Sphere"), BodyMat, FVector(-0.86f, 0.0f, 0.98f), FRotator::ZeroRotator, FVector(0.17f, 0.17f, 0.17f));
	Add(TEXT("Sphere"), BodyMat, FVector(0.86f, 0.0f, 0.98f), FRotator::ZeroRotator, FVector(0.17f, 0.17f, 0.17f));

	// Tapered lower body / hover assembly.
	Add(TEXT("Cone"), BodyMat, FVector(0.0f, 0.0f, 0.96f), FRotator(180.0f, 0.0f, 0.0f), FVector(0.62f, 0.62f, 0.64f));
	Add(TEXT("Sphere"), GlowMID, FVector(0.0f, 0.28f, 1.05f), FRotator::ZeroRotator, FVector(0.3f, 0.3f, 0.3f), nullptr, false);

	// Chest core orb.
	CoreOrb = Add(TEXT("Sphere"), GlowMID, FVector(0.0f, -0.45f, 1.78f), FRotator::ZeroRotator, FVector(0.4f, 0.4f, 0.4f), nullptr, false);
	if (CoreOrb)
	{
		CoreOrb->SetRelativeScale3D(FVector(0.42f));
	}

	// Orbiting rings built from small glowing segments.
	auto MakeRing = [this, Add](const FString& Name, int32 SegmentCount, float Radius, const FVector& Tilt)
	{
		USceneComponent* Pivot = NewObject<USceneComponent>(this, *Name);
		Pivot->SetMobility(EComponentMobility::Movable);
		Pivot->SetupAttachment(AvatarRoot);
		Pivot->SetRelativeLocation(FVector(0.0f, 0.0f, 168.0f));
		Pivot->SetRelativeRotation(FRotator(Tilt.X, Tilt.Y, Tilt.Z));
		Pivot->RegisterComponent();
		for (int32 Index = 0; Index < SegmentCount; ++Index)
		{
			const float Angle = (static_cast<float>(Index) / SegmentCount) * 2.0f * PI;
			const FVector Location(FMath::Cos(Angle) * Radius, FMath::Sin(Angle) * Radius, 0.0f);
			const FRotator Rotation(0.0f, FMath::RadiansToDegrees(Angle) + 90.0f, 0.0f);
			UMaterialInterface* Material = (Index % 3 == 0) ? VisorMID : RingMID;
			if (UStaticMeshComponent* Segment = GridCoreVisuals::AddShape(
					this,
					Pivot,
					TEXT("Cube"),
					Material,
					Location,
					Rotation,
					FVector(0.18f, 0.045f, 0.045f),
					false))
			{
				AvatarShapes.Add(Segment);
			}
		}
		return Pivot;
	};
	RingPivotA = MakeRing(TEXT("RingPivotA"), 20, 0.98f, FVector(24.0f, 0.0f, 12.0f));
	RingPivotB = MakeRing(TEXT("RingPivotB"), 24, 1.2f, FVector(-38.0f, 22.0f, 42.0f));
	RingPivotC = MakeRing(TEXT("RingPivotC"), 16, 1.42f, FVector(72.0f, 14.0f, -28.0f));

	// Small floating sentinel orbs.
	for (int32 Index = 0; Index < 3; ++Index)
	{
		if (UStaticMeshComponent* Orb = GridCoreVisuals::AddShape(
				this, AvatarRoot, TEXT("Sphere"), RingMID, FVector(1.4f, 0.0f, 1.7f), FRotator::ZeroRotator, FVector(0.14f), false))
		{
			OrbitOrbs.Add(Orb);
			AvatarShapes.Add(Orb);
		}
	}

	CoreLight = NewObject<UPointLightComponent>(this);
	CoreLight->SetMobility(EComponentMobility::Movable);
	CoreLight->SetupAttachment(AvatarRoot);
	CoreLight->SetRelativeLocation(FVector(0.0f, -80.0f, 172.0f));
	CoreLight->SetAttenuationRadius(700.0f);
	CoreLight->SetCastShadows(false);
	CoreLight->RegisterComponent();

	ApplyMoodVisuals();
}

void AGridCoreAvatar::SetMood(EGridCoreMood NewMood)
{
	Mood = NewMood;
	if (bBuilt)
	{
		ApplyMoodVisuals();
	}
}

void AGridCoreAvatar::ApplyMoodVisuals()
{
	// LightColor is normalized; Glow/Accent/Ring are scaled for the glow
	// material's emissive multiplier.
	FLinearColor LightColor = FLinearColor(0.25f, 1.0f, 0.6f);
	FLinearColor GlowColor = FLinearColor(0.02f, 0.24f, 0.14f);
	FLinearColor Accent = FLinearColor(0.025f, 0.28f, 0.18f);
	FLinearColor RingColor = FLinearColor(0.02f, 0.22f, 0.32f);
	float LightIntensity = 150.0f;
	switch (Mood)
	{
	case EGridCoreMood::Thinking:
		LightColor = FLinearColor(1.0f, 0.62f, 0.2f);
		GlowColor = FLinearColor(0.42f, 0.2f, 0.03f);
		Accent = FLinearColor(0.5f, 0.26f, 0.04f);
		RingColor = FLinearColor(0.36f, 0.18f, 0.02f);
		LightIntensity = 190.0f;
		break;
	case EGridCoreMood::Speaking:
		LightColor = FLinearColor(0.4f, 0.95f, 1.0f);
		GlowColor = FLinearColor(0.03f, 0.3f, 0.38f);
		Accent = FLinearColor(0.04f, 0.38f, 0.45f);
		RingColor = FLinearColor(0.025f, 0.28f, 0.38f);
		LightIntensity = 230.0f;
		break;
	case EGridCoreMood::Error:
		LightColor = FLinearColor(1.0f, 0.22f, 0.34f);
		GlowColor = FLinearColor(0.4f, 0.05f, 0.07f);
		Accent = FLinearColor(0.48f, 0.07f, 0.09f);
		RingColor = FLinearColor(0.32f, 0.04f, 0.06f);
		LightIntensity = 170.0f;
		break;
	default:
		break;
	}
	if (GlowMID)
	{
		GlowMID->SetVectorParameterValue(TEXT("GlowColor"), GlowColor);
	}
	if (VisorMID)
	{
		VisorMID->SetVectorParameterValue(TEXT("GlowColor"), Accent);
	}
	if (RingMID)
	{
		RingMID->SetVectorParameterValue(TEXT("GlowColor"), RingColor);
	}
	if (CoreLight)
	{
		CoreLight->SetLightColor(LightColor);
		CoreLight->SetIntensity(LightIntensity);
	}
}

void AGridCoreAvatar::Tick(float DeltaSeconds)
{
	Super::Tick(DeltaSeconds);
	Elapsed += DeltaSeconds;

	float Speed = 1.0f;
	float Pulse = 0.03f;
	switch (Mood)
	{
	case EGridCoreMood::Thinking:
		Speed = 2.1f;
		Pulse = 0.055f;
		break;
	case EGridCoreMood::Speaking:
		Speed = 1.45f;
		Pulse = 0.075f;
		break;
	case EGridCoreMood::Error:
		Speed = 0.55f;
		Pulse = 0.02f;
		break;
	default:
		break;
	}

	if (AvatarRoot)
	{
		const float Bob = FMath::Sin(Elapsed * 1.35f) * 0.055f;
		AvatarRoot->SetRelativeLocation(FVector(0.0f, 0.0f, (0.22f + Bob) * 100.0f));
		AvatarRoot->SetRelativeRotation(FRotator(0.0f, FMath::Sin(Elapsed * 0.45f) * 7.0f, 0.0f));
	}
	if (RingPivotA)
	{
		RingPivotA->SetRelativeRotation(FRotator(24.0f, Elapsed * 26.0f * Speed, 12.0f));
	}
	if (RingPivotB)
	{
		RingPivotB->SetRelativeRotation(FRotator(-38.0f, Elapsed * -18.0f * Speed, 42.0f + Elapsed * 8.0f * Speed));
	}
	if (RingPivotC)
	{
		RingPivotC->SetRelativeRotation(FRotator(72.0f + FMath::Sin(Elapsed * 0.7f) * 8.0f, Elapsed * 11.0f * Speed, -28.0f));
	}
	if (CoreOrb)
	{
		const float Scale = 0.42f + FMath::Sin(Elapsed * (Mood == EGridCoreMood::Speaking ? 8.0f : 3.0f)) * Pulse;
		CoreOrb->SetRelativeScale3D(FVector(Scale));
	}
	if (Visor && Mood == EGridCoreMood::Speaking)
	{
		const float Glow = 1.0f + FMath::Sin(Elapsed * 12.0f) * 0.18f;
		Visor->SetRelativeScale3D(FVector(0.4f, 0.075f, 0.12f * Glow));
	}
	else if (Visor)
	{
		Visor->SetRelativeScale3D(FVector(0.4f, 0.075f, 0.12f));
	}

	for (int32 Index = 0; Index < OrbitOrbs.Num(); ++Index)
	{
		if (UStaticMeshComponent* Orb = OrbitOrbs[Index])
		{
			const float Phase = Elapsed * (0.55f + Index * 0.16f) * Speed + Index * 2.1f;
			const float Radius = 1.22f + Index * 0.22f;
			const float Height = 1.65f + FMath::Sin(Phase * 1.3f + Index) * 0.32f;
			Orb->SetRelativeLocation(FVector(FMath::Cos(Phase) * Radius, FMath::Sin(Phase) * Radius, Height) * 100.0f);
		}
	}

	if (CoreLight)
	{
		const float Base = Mood == EGridCoreMood::Speaking ? 230.0f : (Mood == EGridCoreMood::Thinking ? 190.0f : 150.0f);
		const float Multiplier = Mood == EGridCoreMood::Speaking ? 0.42f : 0.16f;
		CoreLight->SetIntensity(Base + FMath::Sin(Elapsed * (Mood == EGridCoreMood::Speaking ? 9.0f : 2.4f)) * Base * Multiplier);
	}
}
