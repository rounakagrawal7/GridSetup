#include "SGridCoreMinimap.h"

#include "Brushes/SlateColorBrush.h"
#include "GridCoreEnvironment.h"
#include "GridCoreGameMode.h"
#include "Rendering/DrawElements.h"
#include "Styling/CoreStyle.h"

void SGridCoreMinimap::Construct(const FArguments& InArgs)
{
	GameMode = InArgs._GameMode;
	BackgroundBrush = MakeShared<FSlateColorBrush>(FLinearColor(0.006f, 0.018f, 0.016f, 0.94f));
	WhiteBrush = MakeShared<FSlateColorBrush>(FLinearColor::White);
	SetVisibility(EVisibility::HitTestInvisible);
}

FVector2D SGridCoreMinimap::ComputeDesiredSize(float LayoutScaleMultiplier) const
{
	return FVector2D(184.0, 184.0);
}

int32 SGridCoreMinimap::OnPaint(
	const FPaintArgs& Args,
	const FGeometry& AllottedGeometry,
	const FSlateRect& MyCullingRect,
	FSlateWindowElementList& OutDrawElements,
	int32 LayerId,
	const FWidgetStyle& InWidgetStyle,
	bool bParentEnabled) const
{
	const FVector2D SizeD = AllottedGeometry.GetLocalSize();
	const FVector2f Size(static_cast<float>(SizeD.X), static_cast<float>(SizeD.Y));
	const FVector2f Center(Size.X * 0.5f, Size.Y * 0.5f);
	const float Radius = FMath::Min(Size.X, Size.Y) * 0.5f - 8.0f;

	// Panel background.
	FSlateDrawElement::MakeBox(
		OutDrawElements,
		LayerId,
		AllottedGeometry.ToPaintGeometry(),
		WhiteBrush.Get(),
		ESlateDrawEffect::None,
		FLinearColor(0.006f, 0.018f, 0.016f, 0.94f));

	auto MakeCircle = [](float RadiusIn, int32 Segments) -> TArray<FVector2f>
	{
		TArray<FVector2f> Points;
		Points.Reserve(Segments + 1);
		for (int32 Index = 0; Index <= Segments; ++Index)
		{
			const float A = (static_cast<float>(Index) / Segments) * 2.0f * PI;
			Points.Add(FVector2f(FMath::Cos(A) * RadiusIn, FMath::Sin(A) * RadiusIn));
		}
		return Points;
	};

	// Radar rings and crosshair.
	{
		const TArray<FVector2f> Circle = MakeCircle(Radius, 64);
		TArray<FVector2f> Points;
		Points.Reserve(Circle.Num());
		for (const FVector2f& P : Circle)
		{
			Points.Add(Center + P);
		}
		FSlateDrawElement::MakeLines(OutDrawElements, LayerId + 1, AllottedGeometry.ToPaintGeometry(), Points, ESlateDrawEffect::None, FLinearColor(0.12f, 0.52f, 0.42f, 0.9f), true, 1.5f);
	}
	for (float RingScale : { 0.34f, 0.67f })
	{
		const TArray<FVector2f> Circle = MakeCircle(Radius * RingScale, 48);
		TArray<FVector2f> Points;
		Points.Reserve(Circle.Num());
		for (const FVector2f& P : Circle)
		{
			Points.Add(Center + P);
		}
		FSlateDrawElement::MakeLines(OutDrawElements, LayerId + 1, AllottedGeometry.ToPaintGeometry(), Points, ESlateDrawEffect::None, FLinearColor(0.1f, 0.32f, 0.28f, 0.55f), true, 1.0f);
	}
	{
		TArray<FVector2f> Cross;
		Cross.Add(Center + FVector2f(-Radius, 0.0f));
		Cross.Add(Center + FVector2f(Radius, 0.0f));
		FSlateDrawElement::MakeLines(OutDrawElements, LayerId + 1, AllottedGeometry.ToPaintGeometry(), Cross, ESlateDrawEffect::None, FLinearColor(0.08f, 0.25f, 0.22f, 0.45f), true, 1.0f);
		Cross.Reset();
		Cross.Add(Center + FVector2f(0.0f, -Radius));
		Cross.Add(Center + FVector2f(0.0f, Radius));
		FSlateDrawElement::MakeLines(OutDrawElements, LayerId + 1, AllottedGeometry.ToPaintGeometry(), Cross, ESlateDrawEffect::None, FLinearColor(0.08f, 0.25f, 0.22f, 0.45f), true, 1.0f);
	}

	auto MapPoint = [Center, Radius](const FVector2D& WorldMeters) -> FVector2f
	{
		const float Range = 360.0f;
		return FVector2f(
			Center.X + static_cast<float>(WorldMeters.X / Range) * Radius,
			Center.Y - static_cast<float>(WorldMeters.Y / Range) * Radius);
	};

	auto DrawDot = [&](const FVector2f& P, float HalfSize, const FLinearColor& Color)
	{
		FSlateDrawElement::MakeBox(
			OutDrawElements,
			LayerId + 2,
			AllottedGeometry.ToPaintGeometry(FVector2f(HalfSize * 2.0f, HalfSize * 2.0f), FSlateLayoutTransform(P - FVector2f(HalfSize, HalfSize))),
			WhiteBrush.Get(),
			ESlateDrawEffect::None,
			Color);
	};

	// Landmarks.
	for (const FGridCoreLandmark& Landmark : AGridCoreEnvironment::GetLandmarks())
	{
		const FVector2f P = MapPoint(Landmark.Position);
		FLinearColor Color = Landmark.Color;
		Color.A = 1.0f;
		const bool bCore = Landmark.Position.IsNearlyZero();
		DrawDot(P, bCore ? 4.2f : 3.0f, Color);
		if (bCore)
		{
			const TArray<FVector2f> Ring = MakeCircle(8.0f, 20);
			TArray<FVector2f> Points;
			for (const FVector2f& R : Ring)
			{
				Points.Add(P + R);
			}
			FSlateDrawElement::MakeLines(OutDrawElements, LayerId + 2, AllottedGeometry.ToPaintGeometry(), Points, ESlateDrawEffect::None, FLinearColor(0.3f, 1.0f, 0.75f, 0.85f), true, 1.3f);
		}
	}

	const AGridCoreGameMode* Mode = GameMode.Get();
	const FVector2D PlayerPos = Mode ? Mode->GetPlayerPosMeters() : FVector2D::ZeroVector;
	const float YawDeg = Mode ? Mode->GetViewYaw() : 90.0f;
	const FVector2f PlayerPx = MapPoint(PlayerPos);
	const float ScreenYaw = FMath::DegreesToRadians(-YawDeg);
	const FVector2f Forward(FMath::Cos(ScreenYaw), FMath::Sin(ScreenYaw));
	const FVector2f Side(-Forward.Y, Forward.X);
	const FVector2f Tip = PlayerPx + Forward * 9.0f;
	const FVector2f Left = PlayerPx - Forward * 5.0f + Side * 5.0f;
	const FVector2f Right = PlayerPx - Forward * 5.0f - Side * 5.0f;
	{
		TArray<FVector2f> Arrow;
		Arrow.Add(Tip);
		Arrow.Add(Left);
		Arrow.Add(Right);
		Arrow.Add(Tip);
		FSlateDrawElement::MakeLines(OutDrawElements, LayerId + 3, AllottedGeometry.ToPaintGeometry(), Arrow, ESlateDrawEffect::None, FLinearColor(0.85f, 1.0f, 0.97f, 1.0f), true, 2.0f);
	}
	DrawDot(PlayerPx, 2.0f, FLinearColor(0.85f, 1.0f, 0.97f, 1.0f));

	// North marker.
	const FSlateFontInfo SmallFont = FCoreStyle::GetDefaultFontStyle(TEXT("Bold"), 8);
	FSlateDrawElement::MakeText(
		OutDrawElements,
		LayerId + 2,
		AllottedGeometry.ToPaintGeometry(FVector2f(20.0f, 14.0f), FSlateLayoutTransform(FVector2f(Center.X - 5.0f, 4.0f))),
		FString(TEXT("N")),
		SmallFont,
		ESlateDrawEffect::None,
		FLinearColor(0.45f, 0.85f, 0.72f, 0.95f));

	return LayerId + 4;
}
