#include "GridCoreAvatar.h"

#include "Animation/AnimSequence.h"
#include "Components/PointLightComponent.h"
#include "Components/SceneComponent.h"
#include "Components/SkeletalMeshComponent.h"
#include "Components/StaticMeshComponent.h"
#include "Engine/SkeletalMesh.h"
#include "GridCoreVisuals.h"
#include "Materials/MaterialInstanceDynamic.h"

namespace
{
	const TCHAR* AvatarMeshPath =
		TEXT("/Game/Grid/Avatar/grid_avatar_single/SkeletalMeshes/grid_avatar_single.grid_avatar_single");
	const float AvatarScale = 1.34f;
	// The imported GLB faces +Y; rotate it to face -Y (toward the arrival camera).
	const float MeshYawOffset = 180.0f;
}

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

UAnimSequence* AGridCoreAvatar::LoadAnim(const TCHAR* Suffix) const
{
	const FString Path = FString::Printf(
		TEXT("/Game/Grid/Avatar/grid_avatar_single/SkeletalMeshes/grid_avatar_single%s.grid_avatar_single%s"),
		Suffix,
		Suffix);
	return LoadObject<UAnimSequence>(nullptr, *Path);
}

void AGridCoreAvatar::BuildAvatar()
{
	UMaterialInterface* BodyMat = GridCoreVisuals::GridMaterial(TEXT("M_GridBody"));
	UMaterialInterface* GlowMat = GridCoreVisuals::GridMaterial(TEXT("M_GridGlow"));

	AvatarRoot = NewObject<USceneComponent>(this, TEXT("AvatarRoot"));
	AvatarRoot->SetMobility(EComponentMobility::Movable);
	AvatarRoot->SetupAttachment(RootComponent);
	AvatarRoot->SetRelativeLocation(FVector::ZeroVector);
	AvatarRoot->RegisterComponent();

	GlowMID = GridCoreVisuals::MakeGlow(this, GlowMat, FLinearColor(0.1f, 1.2f, 0.75f));
	RingMID = GridCoreVisuals::MakeGlow(this, GlowMat, FLinearColor(0.08f, 0.8f, 1.2f));
	VisorMID = GridCoreVisuals::MakeGlow(this, GlowMat, FLinearColor(0.15f, 1.1f, 0.9f));

	IdleAnim = LoadAnim(TEXT("Idle"));
	ThinkingAnim = LoadAnim(TEXT("Thinking"));
	SpeakingAnim = LoadAnim(TEXT("Speaking"));
	ErrorAnim = LoadAnim(TEXT("Error"));

	// Real rigged GRID character imported from SourceAssets/grid_avatar_single.glb.
	if (USkeletalMesh* SkelMesh = LoadObject<USkeletalMesh>(nullptr, AvatarMeshPath))
	{
		AvatarMesh = NewObject<USkeletalMeshComponent>(this, TEXT("GridAvatarMesh"));
		AvatarMesh->SetMobility(EComponentMobility::Movable);
		AvatarMesh->SetupAttachment(AvatarRoot);
		AvatarMesh->SetSkeletalMesh(SkelMesh);
		AvatarMesh->SetCollisionEnabled(ECollisionEnabled::NoCollision);
		AvatarMesh->SetCastShadow(true);
		AvatarMesh->RegisterComponent();
		// The imported mesh has its feet ~10cm above the component origin.
		AvatarMesh->SetRelativeLocation(FVector(0.0f, 0.0f, -10.0f * AvatarScale));
		AvatarMesh->SetRelativeRotation(FRotator(0.0f, MeshYawOffset, 0.0f));
		AvatarMesh->SetRelativeScale3D(FVector(AvatarScale));
		bUsingSkeletalMesh = true;
	}
	else
	{
		BuildProceduralFallback();
	}

	auto Add = [this](const TCHAR* Shape, UMaterialInterface* Material, const FVector& Location, const FRotator& Rotation, const FVector& Scale, USceneComponent* Parent, bool bCastShadow)
	{
		UStaticMeshComponent* Component = GridCoreVisuals::AddShape(
			this,
			Parent ? Parent : AvatarRoot.Get(),
			Shape,
			Material,
			Location,
			Rotation,
			Scale,
			bCastShadow);
		if (Component)
		{
			AvatarShapes.Add(Component);
		}
		return Component;
	};

	// Holographic halo disc at the avatar's feet on the dais.
	HaloDisc = Add(TEXT("Cylinder"), GlowMID, FVector(0.0f, 0.0f, 0.025f), FRotator::ZeroRotator, FVector(4.2f, 4.2f, 0.035f), nullptr, false);

	// Orbiting energy rings frame the character.
	auto MakeRing = [this, Add](const FString& Name, int32 SegmentCount, float Radius, const FVector& Tilt, int32 TintMode)
	{
		USceneComponent* Pivot = NewObject<USceneComponent>(this, *Name);
		Pivot->SetMobility(EComponentMobility::Movable);
		Pivot->SetupAttachment(AvatarRoot);
		Pivot->SetRelativeLocation(FVector(0.0f, 0.0f, 140.0f));
		Pivot->SetRelativeRotation(FRotator(Tilt.X, Tilt.Y, Tilt.Z));
		Pivot->RegisterComponent();
		for (int32 Index = 0; Index < SegmentCount; ++Index)
		{
			const float Angle = (static_cast<float>(Index) / SegmentCount) * 2.0f * PI;
			const FVector Location(FMath::Cos(Angle) * Radius, FMath::Sin(Angle) * Radius, 0.0f);
			const FRotator Rotation(0.0f, FMath::RadiansToDegrees(Angle) + 90.0f, 0.0f);
			UMaterialInterface* Material = (Index % 3 == 0 || TintMode == 0) ? VisorMID.Get() : RingMID.Get();
			Add(TEXT("Cube"), Material, Location, Rotation, FVector(0.24f, 0.055f, 0.055f), Pivot, false);
		}
		return Pivot;
	};
	RingPivotA = MakeRing(TEXT("RingPivotA"), 20, 1.35f, FVector(18.0f, 0.0f, 8.0f), 1);
	RingPivotB = MakeRing(TEXT("RingPivotB"), 24, 1.65f, FVector(-32.0f, 18.0f, 38.0f), 0);
	RingPivotC = MakeRing(TEXT("RingPivotC"), 16, 1.95f, FVector(66.0f, 10.0f, -24.0f), 1);

	for (int32 Index = 0; Index < 3; ++Index)
	{
		if (UStaticMeshComponent* Orb = Add(
				TEXT("Sphere"), RingMID, FVector(1.7f, 0.0f, 1.4f), FRotator::ZeroRotator, FVector(0.22f), nullptr, false))
		{
			OrbitOrbs.Add(Orb);
		}
	}

	// Character key/fill lighting so the human avatar reads clearly at dusk.
	auto AddLight = [this](const FVector& LocationCm, float Intensity, float RadiusCm, const FLinearColor& Color)
	{
		UPointLightComponent* Light = NewObject<UPointLightComponent>(this);
		Light->SetMobility(EComponentMobility::Movable);
		Light->SetupAttachment(AvatarRoot);
		Light->SetRelativeLocation(LocationCm);
		Light->SetIntensity(Intensity);
		Light->SetAttenuationRadius(RadiusCm);
		Light->SetLightColor(Color);
		Light->SetCastShadows(false);
		Light->RegisterComponent();
		return Light;
	};
	CoreLight = AddLight(FVector(0.0f, -65.0f, 135.0f), 700.0f, 900.0f, FLinearColor(0.35f, 1.0f, 0.72f));
	KeyLight = AddLight(FVector(280.0f, -340.0f, 330.0f), 1700.0f, 1600.0f, FLinearColor(1.0f, 0.88f, 0.76f));
	FillLight = AddLight(FVector(-300.0f, -240.0f, 230.0f), 850.0f, 1300.0f, FLinearColor(0.42f, 0.72f, 1.0f));

	ApplyMoodVisuals();
}

void AGridCoreAvatar::BuildProceduralFallback()
{
	UMaterialInterface* BodyMat = GridCoreVisuals::GridMaterial(TEXT("M_GridBody"));
	auto Add = [this](const TCHAR* Shape, UMaterialInterface* Material, const FVector& Location, const FRotator& Rotation, const FVector& Scale, bool bCastShadow)
	{
		if (UStaticMeshComponent* Component = GridCoreVisuals::AddShape(
				this, AvatarRoot, Shape, Material, Location, Rotation, Scale, bCastShadow))
		{
			AvatarShapes.Add(Component);
		}
	};
	Add(TEXT("Sphere"), BodyMat, FVector(0.0f, 0.0f, 1.55f), FRotator::ZeroRotator, FVector(0.85f, 0.65f, 1.05f), true);
	Add(TEXT("Sphere"), BodyMat, FVector(0.0f, 0.0f, 2.36f), FRotator::ZeroRotator, FVector(0.58f, 0.54f, 0.62f), true);
	Add(TEXT("Cylinder"), BodyMat, FVector(0.0f, 0.0f, 0.75f), FRotator::ZeroRotator, FVector(0.5f, 0.5f, 0.9f), true);
	Add(TEXT("Cube"), VisorMID, FVector(0.0f, -0.47f, 2.42f), FRotator::ZeroRotator, FVector(0.4f, 0.075f, 0.12f), false);
	Add(TEXT("Sphere"), GlowMID, FVector(0.0f, -0.44f, 1.62f), FRotator::ZeroRotator, FVector(0.4f), false);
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
	FLinearColor LightColor(0.35f, 1.0f, 0.72f);
	FLinearColor GlowColor(0.1f, 1.25f, 0.75f);
	FLinearColor Accent(0.15f, 1.35f, 1.0f);
	FLinearColor RingColor(0.08f, 0.85f, 1.3f);
	float CoreIntensity = 700.0f;

	switch (Mood)
	{
	case EGridCoreMood::Thinking:
		LightColor = FLinearColor(1.0f, 0.62f, 0.2f);
		GlowColor = FLinearColor(1.5f, 0.6f, 0.08f);
		Accent = FLinearColor(1.6f, 0.7f, 0.12f);
		RingColor = FLinearColor(1.25f, 0.5f, 0.06f);
		CoreIntensity = 900.0f;
		break;
	case EGridCoreMood::Speaking:
		LightColor = FLinearColor(0.45f, 0.95f, 1.0f);
		GlowColor = FLinearColor(0.18f, 1.15f, 1.7f);
		Accent = FLinearColor(0.3f, 1.5f, 1.85f);
		RingColor = FLinearColor(0.12f, 1.0f, 1.55f);
		CoreIntensity = 1100.0f;
		break;
	case EGridCoreMood::Error:
		LightColor = FLinearColor(1.0f, 0.22f, 0.34f);
		GlowColor = FLinearColor(1.6f, 0.1f, 0.16f);
		Accent = FLinearColor(1.7f, 0.12f, 0.2f);
		RingColor = FLinearColor(1.3f, 0.08f, 0.14f);
		CoreIntensity = 850.0f;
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
		CoreLight->SetIntensity(CoreIntensity);
	}

	if (AvatarMesh)
	{
		UAnimSequence* NextAnim = IdleAnim;
		switch (Mood)
		{
		case EGridCoreMood::Thinking:
			NextAnim = ThinkingAnim ? ThinkingAnim.Get() : IdleAnim.Get();
			break;
		case EGridCoreMood::Speaking:
			NextAnim = SpeakingAnim ? SpeakingAnim.Get() : IdleAnim.Get();
			break;
		case EGridCoreMood::Error:
			NextAnim = ErrorAnim ? ErrorAnim.Get() : IdleAnim.Get();
			break;
		default:
			break;
		}
		if (NextAnim && NextAnim != CurrentAnim)
		{
			CurrentAnim = NextAnim;
			AvatarMesh->PlayAnimation(NextAnim, true);
		}
	}
}

void AGridCoreAvatar::Tick(float DeltaSeconds)
{
	Super::Tick(DeltaSeconds);
	Elapsed += DeltaSeconds;

	float Speed = 1.0f;
	switch (Mood)
	{
	case EGridCoreMood::Thinking:
		Speed = 2.1f;
		break;
	case EGridCoreMood::Speaking:
		Speed = 1.5f;
		break;
	case EGridCoreMood::Error:
		Speed = 0.55f;
		break;
	default:
		break;
	}

	if (RingPivotA)
	{
		RingPivotA->SetRelativeRotation(FRotator(18.0f, Elapsed * 24.0f * Speed, 8.0f));
	}
	if (RingPivotB)
	{
		RingPivotB->SetRelativeRotation(FRotator(-32.0f, Elapsed * -16.0f * Speed, 38.0f + Elapsed * 7.0f * Speed));
	}
	if (RingPivotC)
	{
		RingPivotC->SetRelativeRotation(FRotator(66.0f + FMath::Sin(Elapsed * 0.7f) * 8.0f, Elapsed * 10.0f * Speed, -24.0f));
	}
	if (HaloDisc)
	{
		const float Pulse = 1.0f + FMath::Sin(Elapsed * 2.2f) * 0.04f;
		HaloDisc->SetRelativeScale3D(FVector(4.2f * Pulse, 4.2f * Pulse, 0.035f));
	}
	for (int32 Index = 0; Index < OrbitOrbs.Num(); ++Index)
	{
		if (UStaticMeshComponent* Orb = OrbitOrbs[Index])
		{
			const float Phase = Elapsed * (0.5f + Index * 0.16f) * Speed + Index * 2.1f;
			const float Radius = 1.65f + Index * 0.28f;
			const float Height = 1.65f + FMath::Sin(Phase * 1.3f + Index) * 0.42f;
			Orb->SetRelativeLocation(FVector(FMath::Cos(Phase) * Radius, FMath::Sin(Phase) * Radius, Height) * 100.0f);
		}
	}

	if (CoreLight)
	{
		const float Base = Mood == EGridCoreMood::Speaking ? 1100.0f : (Mood == EGridCoreMood::Thinking ? 900.0f : (Mood == EGridCoreMood::Error ? 850.0f : 700.0f));
		const float Rate = Mood == EGridCoreMood::Speaking ? 9.0f : 2.4f;
		const float Amount = Mood == EGridCoreMood::Speaking ? 0.35f : 0.14f;
		CoreLight->SetIntensity(Base + FMath::Sin(Elapsed * Rate) * Base * Amount);
	}
	if (KeyLight)
	{
		KeyLight->SetIntensity(1700.0f + FMath::Sin(Elapsed * 0.8f) * 90.0f);
	}
}
